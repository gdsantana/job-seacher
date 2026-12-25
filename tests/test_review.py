import json

import pytest

from cli.review import list_pending, resolve
from storage import connect


@pytest.fixture
def db(tmp_path):
    db = connect(tmp_path / "db")
    job = {
        "identity_key": "key",
        "source_id": "s",
        "source_url": "https://example.org/vaga?secret=123",
        "role": "Dentista",
        "decision": "review",
        "score": 50,
        "manual_eligible": True,
        "publication_type": "abertura",
        "deadline": "2099-01-01",
    }
    db.execute(
        "INSERT INTO jobs(identity_key,data) VALUES (?,?)", ("key", json.dumps(job))
    )
    db.execute(
        "INSERT INTO reviews(job_id,reason) VALUES (1,'Revisar nome teste@example.org')"
    )
    return db


def test_approval_preserves_reason_and_stays_local(db):
    item = list_pending(db)[0]
    assert item["origin"] == "https://example.org/vaga"
    assert "teste@example.org" not in item["reason"]
    resolve(db, 1, "approve", "Operador", "Conferido", 1)
    row = db.execute("SELECT * FROM reviews").fetchone()
    assert (
        row["reason"] == "Revisar nome teste@example.org"
        and row["resolution"] == "Conferido"
    )
    assert (
        json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])["decision"]
        == "keep"
    )
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0


def test_refuses_ineligible_and_open_conflicts(db):
    job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    job["manual_eligible"] = False
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    with pytest.raises(ValueError):
        resolve(db, 1, "approve", "Operador", "Conferido", 1)
    assert db.execute("SELECT action FROM reviews").fetchone()[0] is None
    resolve(db, 1, "archive", "Operador", "Descartado", 1)
    assert (
        json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])["decision"]
        == "archive"
    )


def test_migration_from_v1(tmp_path):
    path = tmp_path / "db"
    db = connect(path)
    db.execute("ALTER TABLE reviews DROP COLUMN resolution")
    db.execute("PRAGMA user_version=1")
    db.close()
    db = connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 3
    assert "resolution" in [r["name"] for r in db.execute("PRAGMA table_info(reviews)")]


def test_pending_evidence_sources_and_delivery(db):
    db.execute("INSERT INTO sources(id) VALUES('s')")
    db.execute(
        "INSERT INTO documents(source_id,canonical_url) VALUES('s','https://example.org/doc?token=secret')"
    )
    db.execute("INSERT INTO versions(document_id,sha256) VALUES(1,'hash')")
    db.execute(
        "INSERT INTO evidence(job_id,version_id,page,excerpt,method) VALUES(1,1,4,'Contato teste@example.org','ocr')"
    )
    db.execute(
        "INSERT INTO evidence(version_id,page,excerpt,error) VALUES(1,9,'Prazo 15/01/2027','leitura incompleta')"
    )
    db.execute("INSERT INTO reviews(evidence_id,reason) VALUES(2,'Falha na leitura')")
    db.execute(
        "INSERT INTO deliveries(job_id,channel,event,state,reason) VALUES(1,'discord','opening','uncertain','sem resposta')"
    )
    db.execute(
        "INSERT INTO tasks(stage,key,payload,state,next_run,created_at,updated_at,last_error) VALUES('deliver','1','{}','review',0,0,0,'ValueError')"
    )
    db.execute(
        "INSERT INTO tasks(stage,key,payload,state,next_run,created_at,updated_at,last_error) VALUES('fetch','2','{\"source_id\":\"s\"}','review',0,0,0,'TimeoutError')"
    )
    items = list_pending(db)
    first = items[0]
    assert first["evidence"][0]["page"] == 4
    assert "teste@example.org" not in first["evidence"][0]["excerpt"]
    assert first["deliveries"] == [
        {"id": 1, "channel": "discord", "state": "uncertain"}
    ]
    assert items[1]["origin"] == "https://example.org/doc"
    assert items[1]["evidence"][0]["page"] == 9
    (task,) = [i for i in items if i["type"] == "task"]
    assert task["source_id"] == "s" and task["diagnostic"] == "TimeoutError"
    (delivery,) = [i for i in items if i["type"] == "delivery"]
    assert delivery["channel"] == "discord" and delivery["state"] == "uncertain"


def test_approval_uses_configured_eligibility_not_fixed_threshold(db):
    job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    job["score"] = 20
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    resolve(db, 1, "approve", "Operador", "Verificado", 1)
    assert (
        json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])["decision"]
        == "keep"
    )


def test_zero_score_cannot_be_approved(db):
    job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    job["score"] = 0
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    with pytest.raises(ValueError):
        resolve(db, 1, "approve", "Operador", "Verificado", 1)


def change(db, **changes):
    job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    job.update(changes)
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))


def test_operator_vouches_for_an_ingested_job_without_deadline(tmp_path):
    from domain.config import load_config
    from domain.ingest import ingest

    _, profiles = load_config("config", {"firecrawl": object()})
    item = {
        "source_id": "sesc_rs",
        "external_id": "1",
        "source_url": "https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1",
        "publication_type": "abertura",
        "role": "Dentista",
        "employer": "SESC",
        "city": "Porto Alegre",
        "state": "RS",
        "deadline": None,
        "collected_at": "2026-12-18T10:00:00-03:00",
    }
    db = connect(tmp_path / "ingested")
    ingest(db, [item], profiles, origin="firecrawl")
    (review,) = list_pending(db)
    resolve(db, review["id"], "approve", "Operador", "Confirmado", 1_797_600_000)
    row = db.execute("SELECT reason,action FROM reviews").fetchone()
    assert tuple(row) == ("prazo ausente", "approve")
    job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert job["decision"] == "keep"
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0


@pytest.mark.parametrize(
    "changes",
    [
        {"deadline": "2020-01-01"},
        {"registration_open": False, "deadline": None},
        {"registration_start": "2098-01-01"},
        {"publication_type": "resultado"},
        {"decision": "archive"},
    ],
)
def test_closed_future_and_archived_jobs_are_still_refused(db, changes):
    change(db, **changes)
    with pytest.raises(ValueError):
        resolve(db, 1, "approve", "Operador", "Conferido", 1_800_000_000)
    assert db.execute("SELECT action FROM reviews").fetchone()[0] is None


@pytest.mark.parametrize(
    ("state", "accepted"), [("review", True), ("uncertain", False), ("sending", False)]
)
def test_only_unconfirmed_sends_block_approval(db, state, accepted):
    db.execute(
        "INSERT INTO deliveries(job_id,channel,event,state) VALUES(1,'discord','opening',?)",
        (state,),
    )
    if accepted:
        resolve(db, 1, "approve", "Operador", "Conferido", 1)
    else:
        with pytest.raises(ValueError):
            resolve(db, 1, "approve", "Operador", "Conferido", 1)
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == state
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
