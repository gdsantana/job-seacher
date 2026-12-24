"""One scheduler for listings and downloads, one worker for OCR and integrations."""

import json
import os
import re
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from pathlib import Path
from threading import Event

from urllib3.exceptions import HTTPError

import discovery
import storage
from discovery import DiscoveryError, LayoutError, collector
from domain.analysis import analyze, extract_version, requeue_opened
from domain.config import active_profiles
from domain.decision import PII
from integrations import RetryableError
from integrations.delivery import dispatch

NETWORK_ERRORS = (DiscoveryError, HTTPError, OSError, RetryableError)
RETRY_AFTER_FAILURE = 15 * 60
NO_PROFILE = "Nenhum perfil ativo para a fonte"
ROOT = Path(__file__).resolve().parents[1]
PACKAGES = {"cli", "discovery", "domain", "extraction", "integrations", "storage"}


def _sanitize(message):
    message = re.sub(r"\bhttps?://\S+", "[url]", " ".join(message.split()))
    return PII.sub("[removido]", message)[:300]


def _diagnostic(exc):
    """Name a failure, with its message only when this project wrote it.

    Messages raised by libraries may quote the content they failed to read.
    """
    name = type(exc).__name__
    frame = traceback.extract_tb(exc.__traceback__)[-1]
    path = Path(frame.filename)
    if (
        path.is_relative_to(ROOT)
        and path.relative_to(ROOT).parts[0] in PACKAGES
        and (frame.line or "").startswith("raise")
        and str(exc)
    ):
        return f"{name}: {_sanitize(str(exc))}"
    return name


def _partial_failure(errors):
    """Summarize the items lost by a collection that still imported the others."""
    if not errors:
        return None
    causes = dict.fromkeys(
        _sanitize(e["error"])
        for e in errors
        if isinstance(e, dict) and isinstance(e.get("error"), str)
    )
    return f"Coleta parcial, {len(errors)} falha(s): {'; '.join(causes)}"[:300]


def _discover(db, sources, clock, profiles=None, *, scheduled=False):
    errors = 0
    for source in sources:
        if not source["enabled"]:
            continue
        discovery.progress()
        sid = source["id"]
        now = clock()
        row = db.execute(
            "SELECT last_attempt,last_success,last_error FROM sources WHERE id=?",
            (sid,),
        ).fetchone()
        if source.get("structured") and not active_profiles(profiles or [], sid):
            # Explain why nothing is collected, without counting it as an attempt.
            if not row or row["last_error"] != NO_PROFILE:
                db.execute(
                    """INSERT INTO sources(id,last_error) VALUES(?,?)
                    ON CONFLICT(id) DO UPDATE SET last_error=excluded.last_error""",
                    (sid, NO_PROFILE),
                )
            continue
        if scheduled and row and row["last_attempt"] is not None:
            wait = 60 * source["interval_minutes"]
            if row["last_success"] is None or row["last_success"] < row["last_attempt"]:
                wait = min(wait, RETRY_AFTER_FAILURE)
            if now - row["last_attempt"] < wait:
                continue
        try:
            if source.get("structured"):
                from discovery.structured import collect
                from domain.ingest import ingest, open_urls
                from domain.normalize import normalize

                report = collect(source, profiles, open_urls(db, sid, now))
                items = normalize(report, [source])
                with storage.transaction(db):
                    counts = ingest(
                        db,
                        items,
                        profiles,
                        origin="firecrawl",
                        listed_urls=report.get("listed_urls")
                        if sid == "sesc_rs" and report.get("listing_complete")
                        else None,
                        rejected_urls=report.get("rejected") if sid == "gupy" else None,
                        collected_at=report.get("collected_at"),
                    )
                    db.execute(
                        """INSERT INTO sources(id,last_attempt,last_success,last_error) VALUES(?,?,?,?)
                        ON CONFLICT(id) DO UPDATE SET last_attempt=excluded.last_attempt,last_success=excluded.last_success,last_error=excluded.last_error""",
                        (sid, now, clock(), _partial_failure(report.get("errors"))),
                    )
                print(f"{sid}: {counts}")
            else:
                collector.discover(db, source, now)
        except (*NETWORK_ERRORS, ValueError) as exc:
            errors += 1
            diagnostic = _diagnostic(exc)
            db.execute(
                """INSERT INTO sources(id,last_attempt,last_error) VALUES(?,?,?)
                       ON CONFLICT(id) DO UPDATE SET last_attempt=excluded.last_attempt,last_error=excluded.last_error""",
                (sid, now, diagnostic),
            )
            print(f"{sid}: falha na descoberta ({diagnostic})")
    return errors


def drain(db, sources, profiles, clock, *, stages=None, progress=lambda: None):
    stages = list(
        stages if stages is not None else ("fetch", "extract", "analyze", "deliver")
    )
    deliver_after = "deliver" in stages and len(stages) > 1
    if deliver_after:
        stages.remove("deliver")
    active = {
        s["id"]: s
        for s in sources
        if s["enabled"] and (stages == ["deliver"] or not s.get("structured"))
    }
    channels = ["discord"] if os.getenv("DISCORD_WEBHOOK_URL", "").strip() else []
    if "analyze" in stages and not all(
        os.getenv(k) for k in ("HERMES_URL", "HERMES_MODEL", "HERMES_KEY")
    ):
        stages.remove("analyze")
    owner = uuid.uuid4().hex
    while task := storage.claim(
        db, owner, clock(), source_ids=list(active), stages=stages, channels=channels
    ):
        progress()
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
                    dispatch(db, task, clock, profiles, source)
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
                wait = getattr(exc, "retry_after", None)
                storage.fail(
                    db,
                    task,
                    now,
                    type(exc).__name__,
                    max_attempts=5 if retry else 1,
                    delay=None if wait is None else max(30, wait),
                )

    if deliver_after:
        drain(db, sources, profiles, clock, stages=["deliver"], progress=progress)


def run_once(db, sources, profiles, clock):
    errors = _discover(db, sources, clock, profiles)
    requeue_opened(db, clock())
    drain(db, sources, profiles, clock)
    return errors


def serve(path, sources, profiles):
    stop = Event()

    def collect():
        beat = partial(storage.beat, path, "scheduler")
        discovery.progress = beat
        with closing(storage.connect(path)) as db:
            while not stop.is_set():
                beat()
                _discover(db, sources, time.time, profiles, scheduled=True)
                requeue_opened(db, time.time())
                drain(db, sources, profiles, time.time, stages=["fetch"], progress=beat)
                stop.wait(5)

    with (
        closing(storage.connect(path)) as db,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        beat = partial(storage.beat, path, "worker")
        scheduler = pool.submit(collect)
        try:
            while not scheduler.done():
                beat()
                drain(
                    db,
                    sources,
                    profiles,
                    time.time,
                    stages=["extract", "analyze", "deliver"],
                    progress=beat,
                )
                stop.wait(2)
            scheduler.result()
        finally:
            stop.set()
