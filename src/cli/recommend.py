"""Optional read-only ranking of locally eligible opportunities."""

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import integrations
from domain.config import active_profiles, profile_version
from domain.dashboard import list_jobs
from domain.decision import _norm, decision_for_score
from domain.ingest import matches_profile
from integrations.delivery import approved_snapshot, schedule
from storage import transaction


def _priority(job, profile):
    text = _norm(job.get("role", "") + " " + (job.get("specialty") or ""))
    if any(_norm(t) in text for t in profile.get("excluded_terms", [])):
        return False
    if not any(_norm(t) in text for t in profile.get("keywords", [])):
        return False
    weights = profile["weights"]
    score = (
        weights["priority_role"]
        if any(_norm(t) in text for t in profile["priority_keywords"])
        else weights["role"]
    )
    score += (
        weights["city"]
        if _norm(job.get("city") or "")
        in {_norm(x) for x in profile.get("preferred_cities", [])}
        else 0
    )
    score += (
        weights["modality"]
        if _norm(job.get("modality") or "")
        in {_norm(x) for x in profile.get("accepted_modalities", [])}
        else 0
    )
    return decision_for_score(score, profile) == "notify"


def run(db_path, sources, profiles, profile_id, *, queue_discord=False):
    profile = next(
        (p for p in profiles if p["id"] == profile_id and p["enabled"]), None
    )
    if profile is None:
        raise ValueError("Perfil ativo não encontrado")
    path = Path(db_path).resolve()
    uri = path.as_uri() + ("?mode=rw" if queue_discord else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        now = time.time()
        enabled = {s["id"] for s in sources if s["enabled"]}
        db.execute("BEGIN")
        try:
            rows = {
                str(r["id"]): r["data"] for r in db.execute("SELECT id,data FROM jobs")
            }
            projected = list_jobs(db, sources, now)
        finally:
            db.rollback()
        candidates = []
        for item in projected:
            job = json.loads(rows[item["id"]])
            if (
                item["status"] == "open"
                and job.get("source_id") in enabled
                and profile_id in job.get("profiles", [])
                and profile in active_profiles(profiles, job["source_id"])
                and matches_profile(job, profile)
            ):
                candidates.append(item)
        candidates = candidates[:20]
        if not candidates:
            output = {"recomendacoes": []}
            if queue_discord:
                output["enfileiradas"] = []
            print(json.dumps(output, ensure_ascii=False))
            return 0
        public = [
            {k: v for k, v in item.items() if k not in ("source_url", "note", "status")}
            for item in candidates
        ]
        preferences = {
            k: profile.get(k, [])
            for k in (
                "keywords",
                "priority_keywords",
                "preferred_cities",
                "accepted_modalities",
                "excluded_terms",
            )
        }
        ids = integrations.recommend(public, preferences)
        by_id = {item["id"]: item for item in candidates}
        if len(ids) != len(set(ids)) or any(i not in by_id for i in ids):
            raise ValueError("Resposta do Hermes inválida ou incompleta")
        queued = []
        if (
            queue_discord
            and profile.get("preferred_cities")
            and profile.get("accepted_modalities")
        ):
            with transaction(db):
                current = {
                    item["id"]: item for item in list_jobs(db, sources, time.time())
                }
                for job_id in ids:
                    row = db.execute(
                        "SELECT data FROM jobs WHERE id=?", (job_id,)
                    ).fetchone()
                    if (
                        not row
                        or approved_snapshot(row["data"])
                        != approved_snapshot(rows[job_id])
                        or current.get(job_id) != by_id[job_id]
                    ):
                        continue
                    job = json.loads(row["data"])
                    versions = {
                        p["id"]: profile_version(p)
                        for p in active_profiles(profiles, job["source_id"])
                    }
                    native = (
                        job.get("decision") == "notify"
                        and job.get("profile_versions") == versions
                    )
                    offline = (
                        job.get("ingest_origin") in ("offline", "firecrawl")
                        and job.get("decision") == "keep"
                        and _priority(job, profile)
                    )
                    if not (native or offline):
                        continue
                    if schedule(
                        db,
                        job_id,
                        time.time(),
                        approved_data=row["data"],
                        approved_profiles=versions,
                    ):
                        queued.append(job_id)
        output = {"recomendacoes": [by_id[i] for i in ids]}
        if queue_discord:
            output["enfileiradas"] = queued
        print(json.dumps(output, ensure_ascii=False))
    return 0
