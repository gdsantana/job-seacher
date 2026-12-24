"""SQLite persistence. Times are Unix seconds; payloads are JSON objects.

Mutation functions participate in an enclosing transaction(db), if present.
claim(db, owner, now, ttl=300) returns a reservation snapshot; complete,
fail, renew and mark_sending require that snapshot and reject expired leases.
fail accepts an already sanitized diagnostic and retries with bounded backoff.
recover_expired returns expired local work to the queue and marks sends uncertain.
Work that ended in review only runs again through enqueue(reopen=True) or reopen.
"""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# Two loops beat independently, so a stuck one cannot hide behind the other.
HEARTBEATS = ("scheduler", "worker")
# Longer than any single step between beats: 240 s for the model, 120 s for OCR.
HEARTBEAT_LIMIT = 600

SCHEMA = """
CREATE TABLE sources (id TEXT PRIMARY KEY, checkpoint TEXT, last_success REAL, last_attempt REAL, last_error TEXT);
CREATE TABLE documents (id INTEGER PRIMARY KEY, source_id TEXT NOT NULL REFERENCES sources(id), canonical_url TEXT NOT NULL, origin_url TEXT, links TEXT, last_checked REAL, http_status INTEGER, etag TEXT, last_modified TEXT, current_version_id INTEGER REFERENCES versions(id), UNIQUE(source_id, canonical_url));
CREATE TABLE versions (id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents(id), sha256 TEXT NOT NULL, extracted_at REAL, temporary_path TEXT, content BLOB, content_type TEXT, UNIQUE(document_id, sha256));
CREATE TABLE pages (id INTEGER PRIMARY KEY, version_id INTEGER NOT NULL REFERENCES versions(id), page INTEGER NOT NULL, text TEXT, method TEXT, UNIQUE(version_id, page));
CREATE TABLE tasks (id INTEGER PRIMARY KEY, stage TEXT NOT NULL, key TEXT NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','running','sending','uncertain','completed','review')), attempts INTEGER NOT NULL DEFAULT 0, next_run REAL NOT NULL, owner TEXT, lease_until REAL, last_error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE UNIQUE INDEX tasks_active ON tasks(stage, key) WHERE state IN ('pending','running','sending','uncertain','review');
CREATE TABLE analyses (id INTEGER PRIMARY KEY, input_key TEXT NOT NULL, contract TEXT NOT NULL, result TEXT NOT NULL, created_at REAL NOT NULL, UNIQUE(input_key, contract));
CREATE TABLE jobs (id INTEGER PRIMARY KEY, identity_key TEXT UNIQUE, data TEXT NOT NULL);
CREATE TABLE evidence (id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), version_id INTEGER REFERENCES versions(id), page INTEGER, excerpt TEXT, method TEXT, error TEXT);
CREATE TABLE profiles (id TEXT NOT NULL, config_version TEXT NOT NULL, config TEXT NOT NULL, PRIMARY KEY(id, config_version));
CREATE TABLE matches (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), profile_id TEXT NOT NULL, config_version TEXT NOT NULL, decision TEXT NOT NULL, points INTEGER, reason TEXT, FOREIGN KEY(profile_id, config_version) REFERENCES profiles(id, config_version), UNIQUE(job_id, profile_id, config_version));
CREATE TABLE match_history (id INTEGER PRIMARY KEY, match_id INTEGER NOT NULL REFERENCES matches(id), analysis_id INTEGER REFERENCES analyses(id), created_at REAL NOT NULL, points INTEGER, reason TEXT, decision TEXT);
CREATE TABLE reviews (id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), evidence_id INTEGER REFERENCES evidence(id), reason TEXT NOT NULL, author TEXT, action TEXT, acted_at REAL);
CREATE TABLE deliveries (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), channel TEXT NOT NULL, event TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, remote_reference TEXT, reason TEXT, UNIQUE(job_id, channel, event));
CREATE TABLE analysis_versions (analysis_id INTEGER NOT NULL REFERENCES analyses(id), version_id INTEGER NOT NULL REFERENCES versions(id), PRIMARY KEY(analysis_id, version_id));
CREATE TABLE job_versions (job_id INTEGER NOT NULL REFERENCES jobs(id), version_id INTEGER NOT NULL REFERENCES versions(id), PRIMARY KEY(job_id, version_id));
"""


def connect(path):
    """Open and migrate a database; each worker needs its own connection."""
    db = sqlite3.connect(path, isolation_level=None, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    migrate(db)
    return db


def migrate(db):
    """Apply schema migrations to an open connection."""
    with transaction(db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 3:
            raise ValueError("Unsupported database version")
        if version == 0:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("PRAGMA user_version=1")
        if version < 2:
            db.execute("ALTER TABLE reviews ADD COLUMN resolution TEXT")
            db.execute("PRAGMA user_version=2")
        if version < 3:
            for old, new in (("import", "keep"), ("import_and_notify", "notify")):
                db.execute(
                    "UPDATE jobs SET data=json_set(data,'$.decision',?) "
                    "WHERE CASE WHEN json_valid(data) "
                    "THEN json_extract(data,'$.decision') END = ?",
                    (new, old),
                )
                for table in ("matches", "match_history"):
                    db.execute(
                        f"UPDATE {table} SET decision=? WHERE decision=?", (new, old)
                    )
            db.execute("PRAGMA user_version=3")


@contextmanager
def transaction(db):
    """Atomically commit or roll back; nested calls use a savepoint."""
    nested = db.in_transaction
    db.execute("SAVEPOINT storage_transaction" if nested else "BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        if nested:
            db.execute("ROLLBACK TO storage_transaction")
            db.execute("RELEASE storage_transaction")
        else:
            db.rollback()
        raise
    else:
        db.execute("RELEASE storage_transaction" if nested else "COMMIT")


def _heartbeat(path, name):
    path = Path(path)
    return path.with_name(f"{path.name}.{name}.heartbeat")


def beat(path, name):
    """Record that a loop of the process using this database made progress."""
    try:
        _heartbeat(path, name).touch()
    except OSError:
        pass  # The missing beat is itself the alarm, collection must go on.


def is_alive(path, now):
    """Tell whether every loop made progress recently, without opening the database."""
    try:
        return all(
            abs(now - _heartbeat(path, name).stat().st_mtime) <= HEARTBEAT_LIMIT
            for name in HEARTBEATS
        )
    except OSError:
        return False


def job_by_identity(db, identity, identify):
    """Find a job, moving one stored under an older identity formula to this key.

    identify computes the current identity from the stored data. Among duplicates
    left by the older formula, the one already sent or judged takes the key.
    """
    query = "SELECT id,data FROM jobs WHERE identity_key=?"
    if row := db.execute(query, (identity,)).fetchone():
        return row
    with transaction(db):
        for row in db.execute(
            """SELECT id,data FROM jobs WHERE CASE WHEN json_valid(data) THEN
                json_extract(data,'$.notice_id') IS NOT NULL
                AND json_extract(data,'$.external_id') IS NULL END
            ORDER BY EXISTS(SELECT 1 FROM deliveries WHERE job_id=jobs.id
                    AND state IN ('confirmed','sending','uncertain')) DESC,
                EXISTS(SELECT 1 FROM reviews WHERE job_id=jobs.id
                    AND action IN ('approve','archive')) DESC, id"""
        ).fetchall():
            data = json.loads(row["data"])
            try:
                if identify(data) != identity:
                    continue
            except (AttributeError, TypeError, ValueError):
                continue
            if "identity_key" in data:
                data["identity_key"] = identity
            db.execute(
                "UPDATE jobs SET identity_key=?,data=? WHERE id=?",
                (identity, json.dumps(data, ensure_ascii=False), row["id"]),
            )
            return db.execute(query, (identity,)).fetchone()
    return None


def enqueue(db, stage, key, payload, now, *, reopen=False):
    """Enqueue once per active stage/key; return its id.

    With reopen, a task waiting for review goes back to the queue with this
    payload. Deliveries never do: only the operator can repeat an external send.
    """
    if not isinstance(payload, dict):
        raise TypeError("payload must be a dict")
    with transaction(db):
        if reopen:
            db.execute(
                """UPDATE tasks SET payload=?,updated_at=?,state='pending',
                attempts=CASE state WHEN 'review' THEN 0 ELSE attempts END,
                next_run=CASE state WHEN 'review' THEN ? ELSE next_run END
                WHERE stage=? AND key=? AND stage!='deliver' AND state IN ('pending','review')""",
                (json.dumps(payload), now, now, stage, key),
            )
        db.execute(
            "INSERT INTO tasks(stage,key,payload,next_run,created_at,updated_at) VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",
            (stage, key, json.dumps(payload), now, now, now),
        )
        return db.execute(
            "SELECT id FROM tasks WHERE stage=? AND key=? AND state IN ('pending','running','sending','uncertain','review')",
            (stage, key),
        ).fetchone()[0]


def reopen(db, now, task_id=None):
    """Requeue one task, or all, waiting for review; return how many.

    Deliveries, interrupted sends included, are never reopened here.
    """
    return db.execute(
        """UPDATE tasks SET state='pending',attempts=0,next_run=?,updated_at=?
        WHERE state='review' AND stage!='deliver' AND (? IS NULL OR id=?)""",
        (now, now, task_id, task_id),
    ).rowcount


def recover_expired(db, now):
    """Recover expired local leases; external sends require reconciliation."""
    with transaction(db):
        db.execute(
            """UPDATE deliveries SET state='uncertain',reason='Reserva expirou durante envio'
                      WHERE state='sending' AND id IN (
                        SELECT json_extract(payload,'$.delivery_id') FROM tasks
                        WHERE stage='deliver' AND state='sending' AND lease_until<=?)""",
            (now,),
        )
        db.execute(
            "UPDATE tasks SET state=CASE state WHEN 'sending' THEN 'uncertain' ELSE 'pending' END, owner=NULL, lease_until=NULL, updated_at=? WHERE state IN ('running','sending') AND lease_until<=?",
            (now, now),
        )


def claim(db, owner, now, ttl=300, *, source_ids=None, stages=None, channels=None):
    """Reserve the earliest eligible task, returning its immutable snapshot."""
    if not owner or ttl <= 0:
        raise ValueError("owner and positive ttl required")
    with transaction(db):
        recover_expired(db, now)
        filters = [
            json.dumps(values) if values is not None else None
            for values in (source_ids, stages, channels)
        ]
        row = db.execute(
            """SELECT id FROM tasks WHERE state='pending' AND next_run<=?
               AND (? IS NULL OR json_extract(payload, '$.source_id') IN (SELECT value FROM json_each(?)))
               AND (? IS NULL OR stage IN (SELECT value FROM json_each(?)))
               AND (? IS NULL OR stage!='deliver' OR EXISTS (
                    SELECT 1 FROM deliveries WHERE id=json_extract(tasks.payload,'$.delivery_id')
                    AND channel IN (SELECT value FROM json_each(?))))
               ORDER BY next_run,id LIMIT 1""",
            (now, *(value for item in filters for value in (item, item))),
        ).fetchone()
        if row is None:
            return None
        db.execute(
            "UPDATE tasks SET state='running', owner=?, lease_until=?, attempts=attempts+1, updated_at=? WHERE id=?",
            (owner, now + ttl, now, row["id"]),
        )
        return db.execute("SELECT * FROM tasks WHERE id=?", (row["id"],)).fetchone()


def _update(db, task, now, sql, args=()):
    with transaction(db):
        result = db.execute(
            sql
            + " WHERE id=? AND owner=? AND attempts=? AND state IN ('running','sending') AND lease_until>?",
            (*args, task["id"], task["owner"], task["attempts"], now),
        )
        if result.rowcount != 1:
            raise ValueError("Reservation expired or no longer owned")


def complete(db, task, now):
    """Complete a task only while its reservation is current."""
    _update(
        db,
        task,
        now,
        "UPDATE tasks SET state='completed', owner=NULL, lease_until=NULL, updated_at=?",
        (now,),
    )


def renew(db, task, now, ttl=300):
    """Extend a current reservation."""
    if ttl <= 0:
        raise ValueError("positive ttl required")
    _update(
        db, task, now, "UPDATE tasks SET lease_until=?, updated_at=?", (now + ttl, now)
    )


def mark_sending(db, task, now):
    """Persist this state immediately before an external side effect."""
    _update(db, task, now, "UPDATE tasks SET state='sending', updated_at=?", (now,))


def fail(db, task, now, error, max_attempts=5, delay=None):
    """Retry a proven failure or send it to review after max_attempts."""
    if max_attempts < 1 or (delay is not None and delay < 0):
        raise ValueError("invalid retry policy")
    wait = (
        min(3600, 2 ** min(task["attempts"] - 1, 12) * 30) if delay is None else delay
    )
    state = "review" if task["attempts"] >= max_attempts else "pending"
    _update(
        db,
        task,
        now,
        "UPDATE tasks SET state=?, next_run=?, last_error=?, owner=NULL, lease_until=NULL, updated_at=?",
        (state, now + wait, str(error)[:1000], now),
    )


def reconcile(db, task_id, now, *, confirmed):
    """Resolve an uncertain send after confirmation or proven remote absence."""
    if not isinstance(confirmed, bool):
        raise TypeError("confirmed must be bool")
    with transaction(db):
        result = db.execute(
            "UPDATE tasks SET state=?, next_run=?, updated_at=? WHERE id=? AND state='uncertain'",
            ("completed" if confirmed else "pending", now, now, task_id),
        )
        if result.rowcount != 1:
            raise ValueError("Task is not uncertain")
