import json

import pytest

from discovery import DiscoveryError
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
        "unchanged": False,
        "checkpoint": {"etag": "list"},
        "references": [
            {
                "url": "https://example.org/a",
                "origin_url": "https://example.org/",
                "attachments": ["https://example.org/b"],
            }
        ],
    }
    Adapter.response = {
        "unchanged": False,
        "content": b"pdf",
        "content_type": "application/pdf",
        "etag": "v1",
        "last_modified": None,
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
    Adapter.result = {
        "unchanged": True,
        "checkpoint": {"etag": "list"},
        "references": [],
    }
    assert collector.discover(db, source, 4) == 2
    assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 2
    assert db.execute("SELECT last_success FROM sources").fetchone()[0] == 4


def test_fetch_stale_lease_rolls_back_and_invalid_304(setup):
    db, source = setup
    collector.discover(db, source, 1)
    task = claim(db, "worker", 2, ttl=1)
    with pytest.raises(ValueError):
        collector.fetch(db, task, source, lambda: 3)
    assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == 0
    task = claim(db, "worker2", 3)
    Adapter.response = {"unchanged": True}
    with pytest.raises(DiscoveryError):
        collector.fetch(db, task, source, lambda: 4)
    assert db.execute("SELECT count(*) FROM versions").fetchone()[0] == 0
