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


def test_approval_preserves_reason_and_schedules(db):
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
        == "import"
    )
    assert db.execute("SELECT channel FROM deliveries").fetchone()[0] == "jobops"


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
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    assert "resolution" in [r["name"] for r in db.execute("PRAGMA table_info(reviews)")]
