"""One scheduler for listings and downloads, one worker for OCR and integrations."""

import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

from urllib3.exceptions import HTTPError

import storage
from discovery import DiscoveryError, LayoutError, collector
from domain.analysis import analyze, extract_version
from integrations import RetryableError
from integrations.delivery import dispatch

NETWORK_ERRORS = (DiscoveryError, HTTPError, OSError, RetryableError)


def _discover(db, sources, clock, *, scheduled=False):
    errors = 0
    for source in sources:
        if not source["enabled"]:
            continue
        sid = source["id"]
        now = clock()
        if scheduled:
            row = db.execute(
                "SELECT last_attempt FROM sources WHERE id=?", (sid,)
            ).fetchone()
            if (
                row
                and row[0] is not None
                and now - row[0] < 60 * source["interval_minutes"]
            ):
                continue
        try:
            collector.discover(db, source, now)
        except (*NETWORK_ERRORS, ValueError) as exc:
            errors += 1
            db.execute(
                """INSERT INTO sources(id,last_attempt,last_error) VALUES(?,?,?)
                       ON CONFLICT(id) DO UPDATE SET last_attempt=excluded.last_attempt,last_error=excluded.last_error""",
                (sid, now, type(exc).__name__),
            )
            print(f"{sid}: falha na descoberta ({type(exc).__name__})")
    return errors


def drain(db, sources, profiles, clock, *, stages=None):
    active = {s["id"]: s for s in sources if s["enabled"]}
    stages = list(
        stages if stages is not None else ("fetch", "extract", "analyze", "deliver")
    )
    channels = []
    if all(os.getenv(k) for k in ("JOBOPS_URL", "JOBOPS_USER", "JOBOPS_PASSWORD")):
        channels.append("jobops")
    if os.getenv("DISCORD_WEBHOOK_URL"):
        channels.append("discord")
    if "analyze" in stages and not all(
        os.getenv(k) for k in ("HERMES_URL", "HERMES_MODEL", "HERMES_KEY")
    ):
        stages.remove("analyze")
    owner = uuid.uuid4().hex
    while task := storage.claim(
        db, owner, clock(), source_ids=list(active), stages=stages, channels=channels
    ):
        source = active[json.loads(task["payload"])["source_id"]]
        try:
            match task["stage"]:
                case "fetch":
                    collector.fetch(db, task, source, clock)
                case "extract":
                    extract_version(db, task, clock)
                case "analyze":
                    analyze(db, task, profiles, clock)
                case "deliver":
                    dispatch(db, task, clock, profiles)
        except (*NETWORK_ERRORS, ValueError) as exc:
            # A lost reservation or interrupted POST can only be recovered by the queue.
            with storage.transaction(db):
                now = clock()
                current = db.execute(
                    "SELECT * FROM tasks WHERE id=?", (task["id"],)
                ).fetchone()
                if (
                    current["owner"] != owner
                    or current["state"] != "running"
                    or current["lease_until"] <= now
                ):
                    storage.recover_expired(db, now)
                    continue
                retry = not isinstance(exc, (ValueError, LayoutError))
                storage.fail(
                    db, task, now, type(exc).__name__, max_attempts=5 if retry else 1
                )


def run_once(db, sources, profiles, clock):
    errors = _discover(db, sources, clock)
    drain(db, sources, profiles, clock)
    return errors


def serve(path, sources, profiles):
    stop = Event()

    def collect():
        with closing(storage.connect(path)) as db:
            while not stop.is_set():
                _discover(db, sources, time.time, scheduled=True)
                drain(db, sources, profiles, time.time, stages=["fetch"])
                stop.wait(5)

    with (
        closing(storage.connect(path)) as db,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        scheduler = pool.submit(collect)
        try:
            while not scheduler.done():
                drain(
                    db,
                    sources,
                    profiles,
                    time.time,
                    stages=["extract", "analyze", "deliver"],
                )
                stop.wait(2)
            scheduler.result()
        finally:
            stop.set()
