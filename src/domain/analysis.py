"""Connect versioned documents to decisions without holding a lock during OCR or HTTP."""

import hashlib
import json
import os

import extraction
import integrations
from domain.config import active_profiles, profile_version
from domain.decision import decide, select_pages
from integrations.delivery import schedule
from storage import complete, enqueue, transaction

CONTRACT = "opportunities-v1"
RANK = {"archive": 0, "review": 1, "import": 2, "import_and_notify": 3}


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
    if db.execute(
        """SELECT 1 FROM reviews r JOIN evidence e ON r.evidence_id=e.id
                     WHERE e.version_id=? AND r.job_id IS ? AND r.reason=? AND r.action IS NULL""",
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


def _record(db, doc, version_id, item, results, analysis_id, now):
    best = max((r for _, r in results), key=lambda r: (RANK[r["decision"]], r["score"]))
    identity = best["identity_key"]
    if not identity:
        _review(db, version_id, "Identidade insuficiente")
        return
    previous = db.execute(
        "SELECT id,data FROM jobs WHERE identity_key=?", (identity,)
    ).fetchone()
    job = {
        **item,
        **best,
        "source_id": doc["source_id"],
        "source_url": doc["canonical_url"],
        "version_id": version_id,
        "incomplete_profile": best.get("incomplete_profile", False),
        "manual_eligible": best["decision"] == "review" and best["score"] > 0,
        "profiles": [p["id"] for p, r in results if r["decision"] != "archive"],
        "profile_versions": {p["id"]: profile_version(p) for p, _ in results},
    }
    if previous:
        old = json.loads(previous["data"])
        # Keep the first public source stable across syndicated copies.
        job["source_id"] = old["source_id"]
        job["source_url"] = old["source_url"]
        if (
            old.get("deadline") != job.get("deadline")
            or old.get("publication_type") != job["publication_type"]
        ):
            job.update(
                decision="review",
                reason="Alteração de prazo ou publicação",
                manual_eligible=False,
                incomplete_profile=False,
            )
        if (
            old.get("version_id") == version_id
            and old.get("profile_versions") != job["profile_versions"]
            and (old.get("manual_eligible") or old.get("incomplete_profile"))
        ):
            # A refreshed profile may resolve a prior review without a document edit.
            db.execute(
                """UPDATE reviews SET action='reprocessed',author='job-searcher',acted_at=?,
                resolution='Perfil atualizado' WHERE job_id=? AND action IS NULL
                AND reason=?""",
                (now, previous["id"], old["reason"]),
            )
        if db.execute(
            "SELECT 1 FROM reviews WHERE job_id=? AND action='archive'",
            (previous["id"],),
        ).fetchone():
            job.update(
                decision="archive",
                reason="Arquivada pelo operador",
                manual_eligible=False,
                incomplete_profile=False,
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
    if job["decision"] == "review":
        _review(db, version_id, job["reason"], job_id)
    elif (
        job["decision"] in ("import", "import_and_notify")
        and not db.execute(
            "SELECT 1 FROM reviews WHERE job_id=? AND action IS NULL", (job_id,)
        ).fetchone()
    ):
        schedule(db, job_id, now)


def analyze(db, task, profiles, clock):
    payload = json.loads(task["payload"])
    version_id = payload["version_id"]
    profiles = active_profiles(profiles, payload["source_id"])
    pages = [
        dict(p)
        for p in db.execute(
            "SELECT page,text FROM pages WHERE version_id=? ORDER BY page",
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
    if cached:
        items = json.loads(cached["result"])
    elif snippets:
        items = integrations.classify(snippets, keywords)
    else:
        items = []
    now = clock()
    with transaction(db):
        doc = db.execute(
            "SELECT * FROM documents WHERE current_version_id=?", (version_id,)
        ).fetchone()
        complete(db, task, now)
        if not doc:
            return
        if not snippets:
            db.execute(
                "UPDATE tasks SET last_error='Sem indícios nos perfis ativos' WHERE id=?",
                (task["id"],),
            )
            return
        db.execute(
            "INSERT OR IGNORE INTO analyses(input_key,contract,result,created_at) VALUES(?,?,?,?)",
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
            _review(db, version_id, "Hermes não confirmou os indícios encontrados")
        for item in items:
            try:
                results = [(p, decide(item, p, snippets, now)) for p in profiles]
            except ValueError:
                _review(db, version_id, "Dados ou evidências inválidos")
                continue
            _record(db, doc, version_id, item, results, analysis_id, now)


def reprocess(db, profile, sources, now):
    with transaction(db):
        for row in db.execute("""SELECT d.source_id, v.id FROM documents d
                                JOIN versions v ON d.current_version_id=v.id WHERE v.extracted_at IS NOT NULL"""):
            source_id = row["source_id"]
            if source_id in sources and active_profiles([profile], source_id):
                enqueue(
                    db,
                    "analyze",
                    str(row["id"]),
                    {"source_id": source_id, "version_id": row["id"]},
                    now,
                )
