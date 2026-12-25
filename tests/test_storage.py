import json
import os
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from storage import (
    HEARTBEAT_LIMIT,
    HEARTBEATS,
    beat,
    claim,
    complete,
    connect,
    enqueue,
    fail,
    is_alive,
    job_by_identity,
    mark_sending,
    reconcile,
    recover_expired,
    renew,
    reopen,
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


def test_reopen_never_touches_deliveries_or_unfinished_sends():
    db = connect(":memory:")
    for stage, state in (
        ("fetch", "review"),
        ("deliver", "review"),
        ("deliver", "uncertain"),
        ("deliver", "sending"),
        ("extract", "completed"),
        ("analyze", "review"),
    ):
        task_id = enqueue(db, stage, state, {}, 0)
        db.execute("UPDATE tasks SET state=?,attempts=5 WHERE id=?", (state, task_id))

    def untouched():
        return [
            tuple(r) for r in db.execute("SELECT * FROM tasks WHERE id IN (2,3,4,5)")
        ]

    before = untouched()
    assert [reopen(db, 9, task_id) for task_id in range(2, 6)] == [0, 0, 0, 0]
    enqueue(db, "deliver", "review", {"new": 1}, 9, reopen=True)
    assert reopen(db, 9, 1) == 1 and reopen(db, 9) == 1
    assert untouched() == before
    task = claim(db, "w", 9, stages=["fetch"])
    assert (task["id"], task["attempts"]) == (1, 1)


def test_enqueue_reopen_replaces_payload_but_keeps_pending_backoff():
    db = connect(":memory:")
    task_id = enqueue(db, "analyze", "1", {"a": 1}, 0)
    fail(db, claim(db, "w", 0), 0, "temporary")
    assert enqueue(db, "analyze", "1", {"a": 2}, 1, reopen=True) == task_id
    row = db.execute("SELECT * FROM tasks").fetchone()
    assert (row["payload"], row["attempts"], row["next_run"]) == ('{"a": 2}', 1, 30)
    fail(db, claim(db, "w", 30), 31, "permanent", max_attempts=1)
    enqueue(db, "analyze", "1", {"a": 3}, 40)
    assert db.execute("SELECT state FROM tasks").fetchone()[0] == "review"
    enqueue(db, "analyze", "1", {"a": 3}, 40, reopen=True)
    row = db.execute("SELECT * FROM tasks").fetchone()
    assert (row["state"], row["attempts"], row["next_run"]) == ("pending", 0, 40)


def test_older_identity_prefers_the_job_already_sent():
    db = connect(":memory:")
    for key, data in (
        ("a", {"notice_id": "1", "identity_key": "a"}),
        ("b", {"notice_id": "1", "identity_key": "b"}),
        ("c", {"notice_id": "1", "external_id": "9"}),
        ("d", {"notice_id": "2"}),
    ):
        db.execute(
            "INSERT INTO jobs(identity_key,data) VALUES(?,?)", (key, json.dumps(data))
        )
    db.execute("INSERT INTO jobs(identity_key,data) VALUES('x','invalid')")
    db.execute(
        "INSERT INTO deliveries(job_id,channel,event,state) VALUES(2,'discord','opening','confirmed')"
    )

    def identify(job):
        return "new" + job["notice_id"]

    assert job_by_identity(db, "new1", identify)["id"] == 2
    keys = [r[0] for r in db.execute("SELECT identity_key FROM jobs ORDER BY id")]
    assert keys == ["a", "new1", "c", "d", "x"]
    assert json.loads(job_by_identity(db, "new1", identify)["data"]) == {
        "notice_id": "1",
        "identity_key": "new1",
    }
    assert job_by_identity(db, "new3", identify) is None


def test_health_requires_a_recent_beat_of_every_loop(tmp_path):
    path = tmp_path / "jobs.sqlite"
    now = 10_000
    for name in HEARTBEATS:
        assert not is_alive(path, now)
        beat(path, name)
        os.utime(path.with_name(f"jobs.sqlite.{name}.heartbeat"), (now, now))
    assert is_alive(path, now + HEARTBEAT_LIMIT)
    assert not is_alive(path, now + HEARTBEAT_LIMIT + 1)
    beat(tmp_path / "missing" / "db", "worker")
    assert not path.exists()
