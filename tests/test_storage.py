import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from storage import (
    claim,
    complete,
    connect,
    enqueue,
    fail,
    mark_sending,
    reconcile,
    recover_expired,
    renew,
    transaction,
)


def test_restart_atomicity_and_uniqueness(tmp_path):
    path = tmp_path / "db"
    db = connect(path)
    db.execute("INSERT INTO sources(id) VALUES ('s')")
    with pytest.raises(RuntimeError), transaction(db):
        db.execute("INSERT INTO documents(source_id, canonical_url) VALUES ('s','url')")
        enqueue(db, "fetch", "url", {}, 0)
        raise RuntimeError()
    assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 0
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
    with transaction(db):
        db.execute("INSERT INTO documents(source_id, canonical_url) VALUES ('s','url')")
        assert enqueue(db, "fetch", "url", {}, 0) == enqueue(db, "fetch", "url", {}, 0)
    db.close()
    db = connect(path)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 3
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO documents(source_id, canonical_url) VALUES ('s','url')")


def test_v2_decisions_migrate_in_memory_and_remain_idempotent():
    db = connect(":memory:")
    db.execute(
        "INSERT INTO jobs(data) VALUES (?)",
        ('{"decision":"import","nested":{"decision":"import"}}',),
    )
    db.execute(
        "INSERT INTO jobs(data) VALUES (?)", ('{"decision":"import_and_notify"}',)
    )
    db.execute("INSERT INTO jobs(data) VALUES ('not json')")
    db.execute("INSERT INTO profiles(id,config_version,config) VALUES ('p','1','{}')")
    db.execute(
        "INSERT INTO matches(job_id,profile_id,config_version,decision) VALUES (1,'p','1','import')"
    )
    db.execute(
        "INSERT INTO match_history(match_id,created_at,decision) VALUES (1,0,'import_and_notify')"
    )
    db.execute(
        "INSERT INTO tasks(stage,key,payload,next_run,created_at,updated_at) VALUES ('fetch','k','{}',0,0,0)"
    )
    db.execute(
        "INSERT INTO deliveries(job_id,channel,event,state) VALUES (1,'test','event','pending')"
    )
    db.execute("PRAGMA user_version=2")
    db.row_factory = None

    from storage import migrate

    migrate(db)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 3
    data = [
        json.loads(row[0]) for row in db.execute("SELECT data FROM jobs WHERE id < 3")
    ]
    assert data == [
        {"decision": "keep", "nested": {"decision": "import"}},
        {"decision": "notify"},
    ]
    assert db.execute("SELECT data FROM jobs WHERE id=3").fetchone()[0] == "not json"
    assert db.execute("SELECT decision FROM matches").fetchone()[0] == "keep"
    assert db.execute("SELECT decision FROM match_history").fetchone()[0] == "notify"
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 1
    snapshot = [tuple(row) for row in db.execute("SELECT id,data FROM jobs")]
    migrate(db)
    assert [tuple(row) for row in db.execute("SELECT id,data FROM jobs")] == snapshot


def test_rejects_future_database_version_without_changing_it():
    db = connect(":memory:")
    db.execute("PRAGMA user_version=4")
    with pytest.raises(ValueError, match="Unsupported database version"):
        from storage import migrate

        migrate(db)
    assert db.execute("PRAGMA user_version").fetchone()[0] == 4


def test_competing_workers_and_stale_lease(tmp_path):
    path = tmp_path / "db"
    db = connect(path)
    enqueue(db, "extract", "1", {}, 0)

    def worker(owner):
        connection = connect(path)
        try:
            return claim(connection, owner, 0, ttl=10)
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ["a", "b"]))
    (old,) = [row for row in results if row is not None]
    new = claim(db, "new", 10, ttl=10)
    with pytest.raises(ValueError):
        complete(db, old, 11)
    renew(db, new, 11, ttl=20)
    complete(db, new, 21)
    assert db.execute("SELECT state FROM tasks").fetchone()[0] == "completed"


def test_send_uncertainty_and_retry(tmp_path):
    db = connect(tmp_path / "db")
    task_id = enqueue(db, "post", "1", {}, 0)
    task = claim(db, "a", 0, ttl=10)
    mark_sending(db, task, 1)
    recover_expired(db, 10)
    assert claim(db, "b", 10) is None
    assert db.execute("SELECT state FROM tasks").fetchone()[0] == "uncertain"
    reconcile(db, task_id, 11, confirmed=False)
    task = claim(db, "b", 11)
    fail(db, task, 12, "temporary", max_attempts=3)
    assert claim(db, "b", 71) is None
    task = claim(db, "b", 72)
    fail(db, task, 73, "temporary", max_attempts=3)
    assert db.execute("SELECT state FROM tasks").fetchone()[0] == "review"
