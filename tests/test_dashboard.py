import json
from datetime import datetime

import pytest

from domain.dashboard import list_jobs, list_sources, project_jobs
from domain.decision import TZ
from integrations.delivery import schedule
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


NOW = datetime(2026, 12, 19, 12, tzinfo=TZ).timestamp()
SOURCE = {"id": "s", "name": "Fonte", "allowed_domains": ["example.org"]}
JOB = {
    "source_id": "s",
    "source_url": "https://example.org/job",
    "role": "Dentista",
    "employer": "Hospital",
    "city": "Porto Alegre",
    "state": "RS",
    "publication_type": "abertura",
    "decision": "keep",
    "deadline": "2026-12-21",
}


def insert(db, job_id, data):
    db.execute(
        "INSERT INTO jobs VALUES(?,?,?)",
        (job_id, str(job_id), data if isinstance(data, str) else json.dumps(data)),
    )


@pytest.mark.parametrize(
    ("success", "attempt", "error", "status"),
    [
        (NOW - 60, NOW - 60, None, "ok"),
        (NOW - 60, NOW - 90, "2 páginas ignoradas", "partial"),
        (NOW - 3600, NOW - 60, "Falha", "failing"),
        (None, NOW - 60, "Falha", "failing"),
        (NOW - 3 * 3600, NOW - 3 * 3600, None, "ok"),
        (NOW - 3 * 3600 - 1, NOW - 3 * 3600 - 1, None, "stale"),
        (NOW - 4 * 3600, NOW - 4 * 3600, "Parcial", "stale"),
        (None, None, None, "never"),
        ("corrompido", 1e30, None, "never"),
    ],
)
def test_source_status(tmp_path, success, attempt, error, status):
    db = connect(tmp_path / "sources.sqlite")
    db.execute(
        "INSERT INTO sources(id,last_success,last_attempt,last_error) VALUES('s',?,?,?)",
        (success, attempt, error),
    )
    source = SOURCE | {"enabled": True, "interval_minutes": 60}
    (result,) = list_sources(db, [source], NOW)
    assert result["status"] == status
    assert set(result) == {"id", "name", "last_success", "last_attempt", "status"}


def test_only_enabled_configured_sources_are_listed(tmp_path):
    db = connect(tmp_path / "sources.sqlite")
    db.execute("INSERT INTO sources(id,last_success) VALUES('removed',1)")
    enabled = SOURCE | {"enabled": True, "interval_minutes": 60}
    disabled = SOURCE | {"id": "off", "enabled": False}
    assert list_sources(db, [enabled, disabled], NOW) == [
        {
            "id": "s",
            "name": "Fonte",
            "last_success": None,
            "last_attempt": None,
            "status": "never",
        }
    ]


def test_hidden_counts_only_invalid_or_private_rows(tmp_path):
    db = connect(tmp_path / "hidden.sqlite")
    rows = [
        JOB,
        # Invalid or caught by the privacy filters.
        "{broken",
        "[]",
        JOB | {"role": "Contato pessoa@example.org"},
        JOB | {"employer": None},
        JOB | {"source_url": "https://evil.example/job"},
        JOB | {"publication_type": None},
        JOB | {"publication_type": "desconhecido"},
        JOB | {"decision": None},
        # Left out on purpose.
        JOB | {"publication_type": "resultado", "city": None},
        JOB | {"decision": "archive", "city": None},
        JOB | {"source_id": "removed"},
        "{broken but archived",
    ]
    for i, row in enumerate(rows, 1):
        insert(db, i, row)
    db.execute(
        "INSERT INTO reviews(job_id,reason,action) VALUES(?,'revisão','archive')",
        (len(rows),),
    )
    jobs, hidden = project_jobs(db, [SOURCE], NOW)
    assert [job["id"] for job in jobs] == ["1"]
    assert hidden == 8
    assert list_jobs(db, [SOURCE], NOW) == jobs


def test_registration_start_with_time_is_not_hidden(tmp_path):
    db = connect(tmp_path / "start.sqlite")
    insert(db, 1, JOB | {"registration_start": "2026-12-20T08:00:00-03:00"})
    insert(db, 2, JOB | {"registration_start": "2026-12-19T08:00:00-03:00"})
    jobs, hidden = project_jobs(db, [SOURCE], NOW)
    assert [(j["id"], j["status"]) for j in jobs] == [("2", "open"), ("1", "review")]
    assert hidden == 0


def test_approved_job_without_deadline_is_open_after_dated_ones(tmp_path):
    db = connect(tmp_path / "undated.sqlite")
    undated = JOB | {"deadline": None, "decision": "keep"}
    for i, job in enumerate(
        (
            undated,
            JOB,
            undated,  # not approved
            undated | {"deadline_conflict": True},
            undated,  # pending review
            undated,  # outdated version
            undated | {"registration_open": False},
            undated | {"deadline": "a definir"},
            undated | {"decision": "notify"},
        ),
        1,
    ):
        insert(db, i, job)
        if i not in (2, 3):
            db.execute(
                "INSERT INTO reviews(job_id,reason,action) VALUES(?,'prazo ausente','approve')",
                (i,),
            )
    db.execute("INSERT INTO reviews(job_id,reason) VALUES(5,'nova revisão')")
    db.execute("INSERT INTO sources(id) VALUES('s')")
    db.execute(
        "INSERT INTO documents(id,source_id,canonical_url) VALUES(1,'s','https://example.org/job')"
    )
    db.executemany(
        "INSERT INTO versions(id,document_id,sha256) VALUES(?,1,?)",
        [(1, "a"), (2, "b")],
    )
    db.execute("UPDATE documents SET current_version_id=2")
    db.execute("INSERT INTO job_versions VALUES(6,1)")

    jobs = list_jobs(db, [SOURCE], NOW)
    assert [(j["id"], j["status"]) for j in jobs] == [
        ("2", "open"),
        ("1", "open"),
        ("9", "open"),
        ("3", "review"),
        ("4", "review"),
        ("5", "review"),
        ("6", "review"),
        ("8", "review"),
        ("7", "closed"),
    ]
    assert jobs[1]["deadline"] is None
    assert jobs[1]["note"] == "Prazo não informado. Confira a publicação."

    # Shown as open, but never alerted: an alert also requires a valid deadline.
    assert not schedule(db, 9, NOW)
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0
