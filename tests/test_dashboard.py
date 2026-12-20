import json
from datetime import datetime

from domain.dashboard import list_jobs
from domain.decision import TZ
from storage import connect


def test_projection_status_privacy_and_read_only(tmp_path):
    db = connect(tmp_path / "test.sqlite")
    sources = [
        {
            "id": "s",
            "name": "Fonte",
            "allowed_domains": ["example.org"],
            "enabled": False,
        }
    ]
    base = {
        "source_id": "s",
        "source_url": "https://example.org/job?token=secret",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "publication_type": "abertura",
        "decision": "keep",
        "deadline": "2026-12-19",
        "note": "<b>Contato</b> candidate@example.org",
    }
    for i, patch in enumerate(
        (
            {},
            {"deadline": "2026-12-18"},
            {"deadline": None},
            {"deadline_conflict": True},
            {"source_url": "https://evil.example/job"},
        ),
        1,
    ):
        db.execute(
            "INSERT INTO jobs(id,identity_key,data) VALUES(?,?,?)",
            (i, str(i), json.dumps(base | patch)),
        )
    before = db.total_changes
    now = datetime(2026, 12, 19, 23, tzinfo=TZ).timestamp()
    jobs = list_jobs(db, sources, now)
    assert [(j["id"], j["status"]) for j in jobs] == [
        ("1", "open"),
        ("3", "review"),
        ("4", "review"),
        ("2", "closed"),
    ]
    assert jobs[0]["source_url"] == "https://example.org/job"
    assert jobs[0]["note"] == "Inscrições abertas."
    assert db.total_changes == before


def test_public_query_ids_read_only_aliases_and_missing_note(tmp_path):
    db = connect(tmp_path / "compat.sqlite")
    sources = [{"id": "s", "name": "Fonte", "allowed_domains": ["example.org"]}]
    base = {
        "source_id": "s",
        "source_url": "https://example.org/job?token=secret&id=42&vaga=123#private",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "publication_type": "abertura",
        "deadline": "2026-12-21",
    }
    for i, decision in enumerate(("import", "import_and_notify", "review"), 1):
        db.execute(
            "INSERT INTO jobs VALUES(?,?,?)",
            (
                i,
                str(i),
                json.dumps(
                    base
                    | {
                        "decision": decision,
                        "missing_since": "2026-12-18T00:00:00-03:00",
                    }
                ),
            ),
        )
    before = db.total_changes
    jobs = list_jobs(db, sources, datetime(2026, 12, 19, tzinfo=TZ).timestamp())
    assert [job["id"] for job in jobs] == ["1", "2", "3"]
    assert jobs[0]["source_url"] == "https://example.org/job?id=42&vaga=123"
    assert jobs[2]["note"] == "Ausente na última coleta. Confira a publicação."
    assert db.total_changes == before


def test_history_reviews_versions_and_day_boundary(tmp_path):
    db = connect(tmp_path / "history.sqlite")
    sources = [{"id": "s", "name": "Fonte", "allowed_domains": ["example.org"]}]
    base = {
        "source_id": "s",
        "source_url": "https://example.org/edital.pdf",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "publication_type": "abertura",
        "decision": "keep",
        "deadline": "2026-12-19",
    }
    patches = [
        {},
        {"role": "Odontólogo"},
        {"decision": "review"},
        {},
        {"publication_type": "retificação"},
        {},
        {"decision": "archive", "reason": "cargo sem relação com o perfil"},
        {"decision": "archive", "reason": "inscrições encerradas"},
        {"source_url": "https://example.org\\@evil.test/job"},
        {"source_url": "https://example.org.evil.test/job"},
    ]
    for i, patch in enumerate(patches, 1):
        db.execute(
            "INSERT INTO jobs VALUES(?,?,?)", (i, str(i), json.dumps(base | patch))
        )
    db.execute("INSERT INTO reviews(job_id,reason) VALUES(3,'revisão')")
    db.execute(
        "INSERT INTO reviews(job_id,reason,action) VALUES(4,'revisão','archive')"
    )
    db.execute("INSERT INTO sources(id) VALUES('s')")
    db.execute(
        "INSERT INTO documents(id,source_id,canonical_url) VALUES(1,'s','https://example.org/edital.pdf')"
    )
    db.executemany(
        "INSERT INTO versions(id,document_id,sha256) VALUES(?,1,?)",
        [(1, "a"), (2, "b")],
    )
    db.execute("UPDATE documents SET current_version_id=2 WHERE id=1")
    db.execute("INSERT INTO job_versions VALUES(6,1)")
    db.executemany(
        "INSERT INTO profiles VALUES(?,?,?)", [("p1", "v", "{}"), ("p2", "v", "{}")]
    )
    db.executemany(
        "INSERT INTO matches(id,job_id,profile_id,config_version,decision) VALUES(?,?,?,'v','keep')",
        [(1, 1, "p1"), (2, 1, "p2"), (3, 7, "p1"), (4, 8, "p1")],
    )
    db.executemany(
        "INSERT INTO match_history(match_id,created_at,decision) VALUES(?,0,'keep')",
        [(1,), (2,), (3,), (4,)],
    )
    day = datetime(2026, 12, 19, 23, 59, tzinfo=TZ).timestamp()
    jobs = list_jobs(db, sources, day)
    assert [(j["id"], j["status"]) for j in jobs] == [
        ("1", "open"),
        ("2", "open"),
        ("3", "review"),
        ("5", "review"),
        ("6", "review"),
    ]
    next_day = datetime(2026, 12, 20, 0, 0, tzinfo=TZ).timestamp()
    jobs = {j["id"]: j for j in list_jobs(db, sources, next_day)}
    assert jobs["1"]["status"] == jobs["8"]["status"] == "closed"
    assert "7" not in jobs and "4" not in jobs
    assert jobs["6"]["status"] == "review"
    db.execute("INSERT INTO job_versions VALUES(6,2)")
    assert {j["id"]: j for j in list_jobs(db, sources, day)}["6"]["status"] == "open"


def test_explicit_closure_and_strict_domain(tmp_path):
    db = connect(tmp_path / "closure.sqlite")
    sources = [{"id": "s", "name": "Fonte", "allowed_domains": ["example.org"]}]
    base = {
        "source_id": "s",
        "source_url": "https://example.org/job",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "publication_type": "inscricoes encerradas",
        "decision": "archive",
        "reason": "publicação encerrada",
        "salary_brl": 10**400,
    }
    for i, patch in enumerate(
        (
            {},
            {},
            {},
            {"source_url": "https://sub.example.org/job"},
            {"source_url": "https://@example.org/job"},
        ),
        1,
    ):
        db.execute(
            "INSERT INTO jobs VALUES(?,?,?)", (i, str(i), json.dumps(base | patch))
        )
    db.execute("INSERT INTO profiles VALUES('p','v','{}')")
    for i in (1, 2, 4, 5):
        db.execute(
            "INSERT INTO matches(id,job_id,profile_id,config_version,decision) VALUES(?,?,'p','v','archive')",
            (i, i),
        )
        db.execute(
            "INSERT INTO match_history(match_id,created_at,decision) VALUES(?,0,'keep')",
            (i,),
        )
    db.execute("INSERT INTO reviews(job_id,reason) VALUES(2,'pendente')")
    jobs = list_jobs(db, sources, datetime(2026, 12, 20, tzinfo=TZ).timestamp())
    assert [(j["id"], j["status"]) for j in jobs] == [("2", "review"), ("1", "closed")]
    assert jobs[1]["salary_brl"] is None
