import json
from contextlib import closing
from pathlib import Path

from cli.worker import _discover
from storage import connect


def test_structured_schedule_and_failure(tmp_path, monkeypatch):
    from discovery import structured

    source = {
        "id": "gupy",
        "enabled": True,
        "structured": True,
        "interval_minutes": 10,
        "listing_url": "https://oralsin.gupy.io/",
        "allowed_domains": ["oralsin.gupy.io"],
    }
    profiles = [
        {
            "id": "test",
            "enabled": True,
            "keywords": ["dentista"],
            "source_ids": ["gupy"],
        }
    ]
    calls = []

    def collect(source, profiles):
        calls.append(source["id"])
        if len(calls) == 2:
            raise ValueError("private details")
        return {
            "collected_at": "2026-01-01T12:00:00+00:00",
            "map": {"board": "https://oralsin.gupy.io/"},
            "jobs": [],
        }

    monkeypatch.setattr(structured, "collect", collect)
    path = tmp_path / "jobs.db"
    with closing(connect(path)) as db:
        assert _discover(db, [source], lambda: 1000, profiles, scheduled=True) == 0
        assert _discover(db, [source], lambda: 1100, profiles, scheduled=True) == 0
    with closing(connect(path)) as db:
        assert _discover(db, [source], lambda: 1600, profiles, scheduled=True) == 1
        row = db.execute(
            "SELECT last_attempt,last_success,last_error FROM sources WHERE id='gupy'"
        ).fetchone()
        assert tuple(row) == (1600, 1000, "ValueError")
        assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
    assert calls == ["gupy", "gupy"]


def test_structured_cli_test_and_run(tmp_path, monkeypatch, capsys):
    import yaml

    import cli
    from discovery import structured

    root = Path(__file__).parents[1]
    data = yaml.safe_load((root / "config/sources.yaml").read_text())
    source = next(s for s in data["sources"] if s["id"] == "gupy")
    source["enabled"] = True
    (tmp_path / "sources.yaml").write_text(yaml.safe_dump(data))
    (tmp_path / "profiles.yaml").write_text((root / "config/profiles.yaml").read_text())
    report = {
        "collected_at": "2026-01-01T12:00:00+00:00",
        "map": {"board": "https://oralsin.gupy.io/"},
        "jobs": [
            {
                "external_id": "1",
                "source_url": "https://oralsin.gupy.io/jobs/1",
                "role": "Dentista",
                "employer": "Oral Sin",
                "city": "Porto Alegre",
                "state": "RS",
            }
        ],
    }
    monkeypatch.setattr(structured, "collect", lambda source, profiles: report)
    db_path = tmp_path / "db.sqlite"
    args = ["--config", str(tmp_path), "--db", str(db_path), "sources"]
    assert cli.main(args + ["test", "gupy"]) == 0
    assert not db_path.exists()
    from domain.config import load_config
    from domain.ingest import ingest
    from domain.normalize import normalize

    sources, profiles = load_config(tmp_path, {"firecrawl": object()})
    with closing(connect(db_path)) as db:
        assert ingest(db, normalize(report, sources), profiles)["inserted"] == 1
    report["collected_at"] = "2026-01-02T12:00:00+00:00"
    report["jobs"][0]["city"] = "Canoas"
    assert cli.main(args + ["run", "gupy"]) == 0
    assert cli.main(args + ["run", "gupy"]) == 0
    with closing(connect(db_path)) as db:
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
        job = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
        assert job["ingest_origin"] == "firecrawl"
        assert job["history"][0]["ingest_origin"] == "offline"
        assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
    assert "unchanged" in capsys.readouterr().out


def test_source_failure_does_not_stop_next_or_remove_jobs(tmp_path, monkeypatch):
    from discovery import structured
    from domain.config import load_config

    root = Path(__file__).parents[1]
    sources, profiles = load_config(root / "config", {"firecrawl": object()})
    sources = [dict(s, enabled=True) for s in sources if s["id"] in ("gupy", "sesc_rs")]

    def collect(source, profiles):
        if source["id"] == "gupy":
            raise ValueError("failure")
        return {
            "collected_at": "2026-01-01T12:00:00+00:00",
            "listing_url": source["listing_url"],
            "jobs": [
                {
                    "external_id": "2",
                    "source_url": "https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/2",
                    "role": "Dentista",
                    "employer": "SESC",
                    "city": "Porto Alegre",
                }
            ],
        }

    monkeypatch.setattr(structured, "collect", collect)
    with closing(connect(tmp_path / "jobs.db")) as db:
        db.execute("INSERT INTO jobs(identity_key,data) VALUES('existing','{}')")
        assert _discover(db, sources, lambda: 1000, profiles) == 1
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 2
        assert (
            db.execute("SELECT last_error FROM sources WHERE id='gupy'").fetchone()[0]
            == "ValueError"
        )


def test_structured_sources_without_applicable_profiles_are_not_scheduled(
    tmp_path, monkeypatch
):
    from discovery import structured

    source = {
        "id": "gupy",
        "enabled": True,
        "structured": True,
        "interval_minutes": 10,
        "listing_url": "https://oralsin.gupy.io/",
        "allowed_domains": ["oralsin.gupy.io"],
    }
    other_source_profile = {
        "id": "other",
        "enabled": True,
        "keywords": ["dentista"],
        "source_ids": ["sesc_rs"],
    }
    calls = []

    def collect(*_):
        calls.append(True)
        return {
            "collected_at": "2026-01-01T12:00:00+00:00",
            "map": {"board": source["listing_url"]},
            "jobs": [],
        }

    monkeypatch.setattr(structured, "collect", collect)
    with closing(connect(tmp_path / "jobs.db")) as db:
        assert _discover(db, [source], lambda: 1000, [], scheduled=True) == 0
        assert (
            _discover(
                db, [source], lambda: 1001, [other_source_profile], scheduled=True
            )
            == 0
        )
        assert db.execute("SELECT count(*) FROM sources").fetchone()[0] == 0
        active = dict(other_source_profile, source_ids=["gupy"])
        assert _discover(db, [source], lambda: 1002, [active], scheduled=True) == 0
        assert tuple(
            db.execute("SELECT last_attempt,last_success FROM sources").fetchone()
        ) == (1002, 1002)
        assert calls == [True]
