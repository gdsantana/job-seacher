"""Connect versioned documents to decisions without holding a lock during OCR or HTTP."""

import hashlib
import json
import os
from datetime import date, datetime, time

import extraction
import integrations
from domain.config import active_profiles, profile_version
from domain.decision import (
    FUTURE,
    TZ,
    _deadline,
    _norm,
    decide,
    job_identity,
    select_pages,
)
from integrations.delivery import schedule
from storage import complete, enqueue, job_by_identity, transaction

# Change with the prompt, so that a reprocess does not reuse older answers.
CONTRACT = "opportunities-v2"
CHANGED = "Alteração de prazo ou publicação"
# Anything else the model returns is ignored.
FIELDS = (
    "notice_id",
    "publication_type",
    "employer",
    "role_code",
    "role",
    "specialty",
    "city",
    "state",
    "modality",
    "deadline",
    "salary_brl",
    "weekly_hours",
    "evidence",
)
RANK = {"archive": 0, "review": 1, "keep": 2, "notify": 3}


def extract_version(db, task, clock):
    payload = json.loads(task["payload"])
    version = db.execute(
        "SELECT * FROM versions WHERE id=?", (payload["version_id"],)
    ).fetchone()
    pages = extraction.extract(version["content"], version["content_type"])
    now = clock()
    with transaction(db):
        db.executemany(
            "INSERT INTO pages(version_id,page,text,method) VALUES (?,?,?,?)",
            [(version["id"], p["page"], p["text"], p["method"]) for p in pages],
        )
        db.execute(
            "UPDATE versions SET extracted_at=?,content=NULL WHERE id=?",
            (now, version["id"]),
        )
        enqueue(db, "analyze", task["key"], payload, now)
        complete(db, task, now)


def _review(db, version_id, reason, job_id=None):
    # A job has a single open review per reason, whatever version raised it.
    if db.execute(
        """SELECT 1 FROM reviews r LEFT JOIN evidence e ON r.evidence_id=e.id
                     WHERE (r.job_id IS NOT NULL OR e.version_id=?)
                     AND r.job_id IS ? AND r.reason=? AND r.action IS NULL""",
        (version_id, job_id, reason),
    ).fetchone():
        return
    eid = db.execute(
        "INSERT INTO evidence(version_id,job_id,error) VALUES(?,?,?)",
        (version_id, job_id, reason),
    ).lastrowid
    db.execute(
        "INSERT INTO reviews(job_id,evidence_id,reason) VALUES (?,?,?)",
        (job_id, eid, reason),
    )


def _save_match(db, job_id, profile, result, analysis_id, now):
    version = profile_version(profile)
    db.execute(
        "INSERT OR IGNORE INTO profiles VALUES(?,?,?)",
        (profile["id"], version, json.dumps(profile)),
    )
    values = result["decision"], result["score"], result["reason"]
    match = db.execute(
        """INSERT INTO matches(job_id,profile_id,config_version,decision,points,reason)
        VALUES(?,?,?,?,?,?) ON CONFLICT(job_id,profile_id,config_version)
        DO UPDATE SET decision=excluded.decision,points=excluded.points,reason=excluded.reason RETURNING id""",
        (job_id, profile["id"], version, *values),
    ).fetchone()
    db.execute(
        "INSERT INTO match_history(match_id,analysis_id,created_at,decision,points,reason) VALUES(?,?,?,?,?,?)",
        (match["id"], analysis_id, now, *values),
    )


def _is_retification_of(old, old_publication):
    return old_publication == "abertura" or bool(old.get("retification_linked"))


def _record(db, doc, version_id, item, results, analysis_id, now):
    best = max((r for _, r in results), key=lambda r: (RANK[r["decision"]], r["score"]))
    identity, publication = best["identity_key"], best["publication_type"]
    previous = job_by_identity(db, identity, job_identity)
    job = {
        **{field: item.get(field) for field in FIELDS},
        **best,
        "source_id": doc["source_id"],
        "source_url": doc["canonical_url"],
        "version_id": version_id,
        "incomplete_profile": best.get("incomplete_profile", False),
        # What the document says, kept apart from what an operator decides.
        "analysis_reason": best["reason"],
        "analysis_publication": publication,
        "retification_linked": False,
        "profiles": [p["id"] for p, r in results if r["decision"] != "archive"],
        "profile_versions": {p["id"]: profile_version(p) for p, _ in results},
    }
    if previous:
        old = json.loads(previous["data"])
        # Keep the first public source stable across syndicated copies.
        job["source_id"] = old["source_id"]
        job["source_url"] = old["source_url"]
        old_publication = old.get("analysis_publication", old.get("publication_type"))
        if old_publication is not None:
            old_publication = _norm(old_publication).replace("_", " ")
        if publication == "retificacao" and _is_retification_of(old, old_publication):
            job["retification_linked"] = True
            if job["deadline"] is None:
                # A retification that is silent about the period does not revoke it.
                job["deadline"] = old.get("deadline")
                job["registration_start"] = old.get("registration_start")
        changed = (
            _deadline(old.get("deadline")) != _deadline(job["deadline"])
            or old_publication != publication
        )
        if (
            changed
            and old.get("version_id") != version_id
            and db.execute(
                """SELECT 1 FROM job_versions JOIN documents ON current_version_id=?
                WHERE job_id=? AND version_id=?""",
                (old.get("version_id"), previous["id"], version_id),
            ).fetchone()
        ):
            # Reading the original notice again does not undo a later publication.
            return
        held = db.execute(
            """SELECT reason FROM reviews WHERE job_id=? AND action IS NULL
            AND (reason=? OR evidence_id IS NULL) ORDER BY id LIMIT 1""",
            (previous["id"], CHANGED),
        ).fetchone()
        actions = {
            row["action"]
            for row in db.execute(
                "SELECT action FROM reviews WHERE job_id=?", (previous["id"],)
            )
        }
        if "archive" in actions:
            job.update(
                decision="archive",
                reason="Arquivada pelo operador",
                incomplete_profile=False,
            )
        elif changed or held:
            job.update(
                decision="review",
                reason=CHANGED if changed else held["reason"],
                incomplete_profile=False,
            )
        elif (
            "approve" in actions
            and old.get("decision") == "keep"
            and job["decision"] == "review"
            and old.get("analysis_reason", old.get("reason")) == best["reason"]
        ):
            # The operator already accepted this same pending point.
            job.update(decision="keep", publication_type="abertura")
    job["manual_eligible"] = (
        job["decision"] == "review"
        and best["score"] > 0
        and (publication in (None, "abertura") or job["retification_linked"])
    )
    job_id = db.execute(
        """INSERT INTO jobs(identity_key,data) VALUES(?,?)
        ON CONFLICT(identity_key) DO UPDATE SET data=excluded.data RETURNING id""",
        (identity, json.dumps(job)),
    ).fetchone()["id"]
    added = db.execute(
        "INSERT OR IGNORE INTO job_versions VALUES(?,?)", (job_id, version_id)
    )
    if added.rowcount:
        for ev in job["evidence"]:
            db.execute(
                """INSERT INTO evidence(job_id,version_id,page,excerpt,method)
                SELECT ?,version_id,page,?,method FROM pages WHERE version_id=? AND page=?""",
                (job_id, ev["text"], version_id, ev["page"]),
            )
    for profile, result in results:
        _save_match(db, job_id, profile, result, analysis_id, now)
    # Reviews opened by an earlier analysis end with their cause. A change of
    # deadline or publication always waits for the operator.
    db.execute(
        """UPDATE reviews SET action='reprocessed',author='job-searcher',acted_at=?,
        resolution='Pendência resolvida na reavaliação' WHERE job_id=? AND action IS NULL
        AND evidence_id IS NOT NULL AND reason<>? AND reason IS NOT ?""",
        (
            now,
            job_id,
            CHANGED,
            job["reason"] if job["decision"] == "review" else None,
        ),
    )
    if job["decision"] == "review":
        _review(db, version_id, job["reason"], job_id)
    elif (
        job["decision"] == "notify"
        and not db.execute(
            "SELECT 1 FROM reviews WHERE job_id=? AND action IS NULL", (job_id,)
        ).fetchone()
    ):
        schedule(db, job_id, now)


def _close_document_reviews(db, document_id, version_id, current, now):
    """Close reviews without a job that the latest analysis did not raise again."""
    db.execute(
        """UPDATE reviews SET action='reprocessed',author='job-searcher',acted_at=?,
        resolution='Pendência resolvida na reavaliação'
        WHERE job_id IS NULL AND action IS NULL AND evidence_id IN (
            SELECT e.id FROM evidence e JOIN versions v ON v.id=e.version_id
            WHERE v.document_id=? AND e.error=reviews.reason AND NOT (
                e.version_id=? AND e.error IN (SELECT value FROM json_each(?))))""",
        (now, document_id, version_id, json.dumps(sorted(current))),
    )


def _is_usable(items, profile, pages, now):
    for item in items:
        try:
            decide(item, profile, pages, now)
            return True
        except ValueError:
            continue
    return False


def analyze(db, task, profiles, clock):
    payload = json.loads(task["payload"])
    version_id = payload["version_id"]
    profiles = active_profiles(profiles, payload["source_id"])
    pages = [
        dict(p)
        for p in db.execute(
            "SELECT page,text,method FROM pages WHERE version_id=? ORDER BY page",
            (version_id,),
        )
    ]
    snippets = select_pages(pages, profiles)
    keywords = sorted({k for p in profiles for k in p["keywords"]})
    input_key = hashlib.sha256(
        json.dumps(
            [snippets, keywords, os.getenv("HERMES_MODEL")], sort_keys=True
        ).encode()
    ).hexdigest()
    cached = db.execute(
        "SELECT * FROM analyses WHERE input_key=? AND contract=?", (input_key, CONTRACT)
    ).fetchone()
    items = json.loads(cached["result"]) if cached else None
    if (
        items is not None
        and payload.get("refresh")
        and not _is_usable(items, profiles[0], snippets, clock())
    ):
        items = None
    fresh = items is None
    if fresh:
        items = integrations.classify(snippets, keywords) if snippets else []
    now = clock()
    raised = set()
    with transaction(db):
        doc = db.execute(
            "SELECT * FROM documents WHERE current_version_id=?", (version_id,)
        ).fetchone()
        complete(db, task, now)
        if not doc:
            return
        if not snippets:
            if profiles:
                if any(p["method"] in ("ocr_partial", "ocr_unreadable") for p in pages):
                    raised.add("Leitura parcial do documento")
                    _review(db, version_id, "Leitura parcial do documento")
                _close_document_reviews(db, doc["id"], version_id, raised, now)
            db.execute(
                "UPDATE tasks SET last_error='Sem indícios nos perfis ativos' WHERE id=?",
                (task["id"],),
            )
            return
        if fresh:
            db.execute(
                """INSERT INTO analyses(input_key,contract,result,created_at) VALUES(?,?,?,?)
                ON CONFLICT(input_key,contract) DO UPDATE SET
                result=excluded.result,created_at=excluded.created_at""",
                (input_key, CONTRACT, json.dumps(items), now),
            )
        analysis_id = db.execute(
            "SELECT id FROM analyses WHERE input_key=? AND contract=?",
            (input_key, CONTRACT),
        ).fetchone()[0]
        db.execute(
            "INSERT OR IGNORE INTO analysis_versions VALUES(?,?)",
            (analysis_id, version_id),
        )
        if not items:
            raised.add("Hermes não confirmou os indícios encontrados")
        for item in items:
            try:
                results = [(p, decide(item, p, snippets, now)) for p in profiles]
            except ValueError as exc:
                raised.add(f"Dados ou evidências inválidos: {exc}")
                continue
            _record(db, doc, version_id, item, results, analysis_id, now)
        for reason in sorted(raised):
            _review(db, version_id, reason)
        _close_document_reviews(db, doc["id"], version_id, raised, now)


def requeue_opened(db, now):
    """Queue the notices whose registrations have opened since they were read.

    The stored pages and analysis are reused, without OCR or a new model call.
    """
    for row in db.execute(
        """SELECT DISTINCT json_extract(j.data,'$.registration_start') start,
            d.current_version_id version_id, d.source_id
        FROM reviews r JOIN jobs j ON j.id=r.job_id
        JOIN documents d ON d.current_version_id=json_extract(j.data,'$.version_id')
        WHERE r.action IS NULL AND r.reason=?""",
        (FUTURE,),
    ).fetchall():
        # Jobs stored before the start date was recorded are read once a day.
        since = now - 86400
        if row["start"]:
            start = date.fromisoformat(row["start"])
            since = datetime.combine(start, time.min, TZ).timestamp()
        if (
            since > now
            or db.execute(
                "SELECT 1 FROM tasks WHERE stage='analyze' AND key=? AND created_at>=?",
                (str(row["version_id"]), since),
            ).fetchone()
        ):
            continue
        enqueue(
            db,
            "analyze",
            str(row["version_id"]),
            {"source_id": row["source_id"], "version_id": row["version_id"]},
            now,
        )


def reprocess(db, profile, sources, now):
    """Queue current versions again, asking the model anew where it was no use."""
    with transaction(db):
        for row in db.execute("""SELECT d.source_id, v.id FROM documents d
                                JOIN versions v ON d.current_version_id=v.id WHERE v.extracted_at IS NOT NULL"""):
            source_id = row["source_id"]
            if source_id in sources and active_profiles([profile], source_id):
                enqueue(
                    db,
                    "analyze",
                    str(row["id"]),
                    {
                        "source_id": source_id,
                        "version_id": row["id"],
                        "refresh": True,
                    },
                    now,
                    reopen=True,
                )
