import json

import pytest

from discovery import collector
from storage import claim, connect


class Adapter:
    result = None
    response = None

    def __init__(self, source):
        pass

    def discover(self, source, checkpoint):
        return self.result

    def fetch(self, reference):
        return self.response


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setitem(collector.ADAPTERS, "mock", Adapter)
    Adapter.result = {
        "checkpoint": {},
        "references": [
            {
                "url": "https://example.org/a",
                "origin_url": "https://example.org/",
                "attachments": ["https://example.org/b"],
            }
        ],
    }
    Adapter.response = {
        "content": b"pdf",
        "content_type": "application/pdf",
    }
    return connect(tmp_path / "db"), {"id": "s", "adapter": "mock"}


def test_discovery_revalidation_and_version_reuse(setup):
    db, source = setup
    assert collector.discover(db, source, 1) == 2
    docs = db.execute("SELECT * FROM documents ORDER BY id").fetchall()
    assert json.loads(docs[0]["links"]) == ["https://example.org/b"]
    assert docs[1]["origin_url"] == docs[0]["canonical_url"]
    task = claim(db, "worker", 2)
    collector.fetch(db, task, source, lambda: 3)
    version = db.execute("SELECT * FROM versions").fetchone()
    assert version["content"] == b"pdf"
    assert (
        db.execute("SELECT count(*) FROM tasks WHERE stage='extract'").fetchone()[0]
        == 1
    )
    assert collector.discover(db, source, 4) == 2
    assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 2
    assert db.execute("SELECT last_success FROM sources").fetchone()[0] == 4


def test_fetch_stale_lease_rolls_back_and_retries(setup):
    db, source = setup
    collector.discover(db, source, 1)
    task = claim(db, "worker", 2, ttl=1)
    with pytest.raises(ValueError):
        collector.fetch(db, task, source, lambda: 3)
    assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == 0
    task = claim(db, "worker2", 3)
    collector.fetch(db, task, source, lambda: 4)
    assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == 1


def test_reappearing_version_is_reanalyzed_without_extract(setup):
    from storage import enqueue

    db, source = setup
    collector.discover(db, source, 1)
    first_task = claim(db, "worker", 2, stages=["fetch"])
    collector.fetch(db, first_task, source, lambda: 2)
    first = db.execute("SELECT * FROM versions").fetchone()
    db.execute(
        "UPDATE versions SET extracted_at=3, content=NULL WHERE id=?", (first["id"],)
    )
    db.execute("UPDATE tasks SET state='completed' WHERE stage='extract'")
    document_id = first["document_id"]
    db.execute(
        "UPDATE tasks SET state='completed' WHERE stage='fetch' AND state='pending'"
    )
    for now, content in ((4, b"new PDF"), (5, b"pdf")):
        Adapter.response = {**Adapter.response, "content": content}
        enqueue(
            db,
            "fetch",
            str(document_id),
            {"source_id": "s", "document_id": document_id},
            now,
        )
        task = claim(db, "worker", now, stages=["fetch"])
        collector.fetch(db, task, source, lambda now=now: now)
        if now == 4:
            db.execute("UPDATE tasks SET state='completed' WHERE stage='extract'")
    assert (
        db.execute(
            "SELECT current_version_id FROM documents WHERE id=?", (document_id,)
        ).fetchone()[0]
        == first["id"]
    )
    assert (
        db.execute(
            "SELECT count(*) FROM tasks WHERE stage='analyze' AND key=? AND state='pending'",
            (str(first["id"]),),
        ).fetchone()[0]
        == 1
    )
    assert (
        db.execute(
            "SELECT count(*) FROM tasks WHERE stage='extract' AND key=? AND state='pending'",
            (str(first["id"]),),
        ).fetchone()[0]
        == 0
    )


def test_new_listing_keeps_old_attachments_but_not_old_pages(setup):
    db, source = setup
    collector.discover(db, source, 1)
    db.execute("UPDATE tasks SET state='completed'")
    Adapter.result = {
        "checkpoint": {},
        "references": [],
    }
    assert collector.discover(db, source, 2) == 1
    pending = db.execute(
        "SELECT d.canonical_url FROM tasks t JOIN documents d ON d.id=CAST(t.key AS INTEGER) WHERE t.state='pending'"
    ).fetchall()
    assert [row[0] for row in pending] == ["https://example.org/b"]
    db.execute("UPDATE tasks SET state='completed'")
    assert collector.discover(db, source, 3) == 1
    pending = db.execute(
        "SELECT d.canonical_url FROM tasks t JOIN documents d ON d.id=CAST(t.key AS INTEGER) WHERE t.state='pending'"
    ).fetchall()
    assert [row[0] for row in pending] == ["https://example.org/b"]


def test_next_discovery_reopens_failed_download_but_not_failed_extraction(setup):
    db, source = setup
    collector.discover(db, source, 1)
    db.execute("UPDATE tasks SET state='review',attempts=5")
    db.execute(
        "INSERT INTO tasks(stage,key,payload,state,next_run,created_at,updated_at) VALUES('extract','1','{}','review',0,0,0)"
    )
    collector.discover(db, source, 100)
    assert [
        tuple(row)
        for row in db.execute("SELECT stage,state,attempts FROM tasks ORDER BY id")
    ] == [("fetch", "pending", 0), ("fetch", "pending", 0), ("extract", "review", 0)]
