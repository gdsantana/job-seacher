import json
import sqlite3
import time
from contextlib import closing
from threading import Event, Thread
from wsgiref.util import setup_testing_defaults

import cli.api
from cli import main
from cli.api import FIELDS, application
from storage import connect


def request(app, path="/api/v1/jobs", method="GET"):
    env = {}
    setup_testing_defaults(env)
    env.update(PATH_INFO=path, REQUEST_METHOD=method, QUERY_STRING="secret=hidden")
    response = {}

    def start(status, headers):
        response.update(status=status, headers=dict(headers))

    response["body"] = json.loads(b"".join(app(env, start)))
    return response


def test_read_only_projection_and_empty(tmp_path, monkeypatch):
    path = tmp_path / "jobs.sqlite"
    with closing(connect(path)):
        pass
    calls = []

    def jobs(db, sources, now):
        calls.append((sources, now))
        assert isinstance(db.execute("select 1 as n").fetchone(), sqlite3.Row)
        try:
            db.execute("create table forbidden (x)")
            assert False, "connection should be read-only"
        except sqlite3.OperationalError:
            pass
        return [{**dict.fromkeys(FIELDS), "id": "1", "secret": "hidden"}], 2

    monkeypatch.setattr("cli.api.project_jobs", jobs)
    response = request(application(path, [{"id": "source"}]))
    assert response["status"] == "200 OK"
    assert response["body"]["as_of"].endswith("-03:00")
    assert set(response["body"]["jobs"][0]) == set(FIELDS)
    assert response["body"]["hidden"] == 2
    assert len(calls) == 1
    monkeypatch.setattr("cli.api.project_jobs", lambda *args: ([], 0))
    body = request(application(path, []))["body"]
    assert body["jobs"] == body["sources"] == []


def test_source_health_does_not_expose_diagnostic(tmp_path):
    path = tmp_path / "jobs.sqlite"
    with closing(connect(path)) as db:
        db.execute(
            "INSERT INTO sources(id,last_success,last_attempt,last_error) VALUES('s',0,60,'private diagnostic')"
        )
    source = {"id": "s", "name": "Fonte", "enabled": True, "interval_minutes": 60}
    body = request(application(path, [source]))["body"]
    assert body["sources"] == [
        {
            "id": "s",
            "name": "Fonte",
            "last_success": "1969-12-31T21:00:00-03:00",
            "last_attempt": "1969-12-31T21:01:00-03:00",
            "status": "failing",
        }
    ]
    assert "private" not in json.dumps(body)


def test_waits_for_short_collector_commit(tmp_path):
    path = tmp_path / "jobs.sqlite"
    with closing(connect(path)):
        pass
    locked = Event()

    def commit():
        with closing(sqlite3.connect(path, isolation_level=None)) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            locked.set()
            time.sleep(0.5)
            writer.execute("COMMIT")

    writer = Thread(target=commit)
    writer.start()
    try:
        assert locked.wait(5)
        assert request(application(path, []))["status"] == "200 OK"
    finally:
        writer.join()
    assert cli.api.DB_TIMEOUT < 2


def test_unavailable_and_routes(tmp_path):
    path = tmp_path / "missing" / "jobs.sqlite"
    app = application(path, [])
    assert request(app)["body"] == {"error": "database_unavailable"}
    assert request(app)["status"].startswith("503")
    assert not path.parent.exists()
    assert request(app, method="POST")["status"].startswith("405")
    assert request(app, path="/other")["status"].startswith("404")
    path.parent.mkdir()
    path.write_text("invalid sqlite")
    assert request(app)["status"].startswith("503")


def test_init_db_does_not_require_config(tmp_path):
    path = tmp_path / "nested" / "jobs.sqlite"
    assert (
        main(["--db", str(path), "--config", str(tmp_path / "missing"), "init-db"]) == 0
    )
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("select name from sqlite_master where name='jobs'").fetchone()
    response = request(application(path, []))
    assert response["status"] == "200 OK"
    assert response["body"]["jobs"] == []


def test_cli_api_host_and_port(tmp_path, monkeypatch):
    monkeypatch.setattr("cli.load_config", lambda *args: ([], []))
    calls = []
    monkeypatch.setattr(cli.api, "serve", lambda *args: calls.append(args))
    base = ["--db", str(tmp_path / "jobs.sqlite"), "api"]

    assert main(base) == 0
    assert calls[-1][2:] == (8000, "127.0.0.1")
    assert main(base + ["--host", "0.0.0.0", "--port", "8123"]) == 0
    assert calls[-1][2:] == (8123, "0.0.0.0")


def test_persisted_jobs_are_visible_across_instances_without_side_effects(tmp_path):
    path = tmp_path / "jobs.sqlite"
    source = {"id": "s", "name": "Fonte", "allowed_domains": ["example.org"]}
    job = {
        "source_id": "s",
        "source_url": "https://example.org/job?token=secret",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "publication_type": "abertura",
        "decision": "keep",
        "deadline": "2099-01-01",
        "evidence": [{"text": "private evidence"}],
        "reason": "private reason",
        "profiles": ["private profile"],
    }
    with closing(connect(path)) as writer:
        writer.execute(
            "INSERT INTO jobs(identity_key,data) VALUES(?,?)",
            ("job-1", json.dumps(job)),
        )
        writer.commit()
        before = writer.execute("SELECT * FROM tasks").fetchall()
        first = request(application(path, [source]))
        assert first["status"] == "200 OK"
        assert first["headers"]["Cache-Control"] == "no-store"
        public = first["body"]["jobs"][0]
        assert set(public) == set(FIELDS)
        assert public["role"] == "Dentista"
        assert public["source_url"] == "https://example.org/job"
        assert isinstance(public["note"], str)
        assert "private" not in json.dumps(first["body"])
        job["role"] = "Cirurgião-dentista"
        writer.execute(
            "UPDATE jobs SET data=? WHERE identity_key=?", (json.dumps(job), "job-1")
        )
        writer.commit()
        second = request(application(path, [source]))
        assert second["body"]["jobs"][0]["role"] == "Cirurgião-dentista"
        assert second["body"]["jobs"][0]["id"] == public["id"]
        assert json.loads(writer.execute("SELECT data FROM jobs").fetchone()[0]) == job
        assert writer.execute("SELECT * FROM tasks").fetchall() == before
