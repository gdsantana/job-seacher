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

    def collect(source, profiles, known_urls):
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
    monkeypatch.setattr(structured, "collect", lambda *_: report)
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

    def collect(source, profiles, known_urls):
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
        changes = db.total_changes
        assert _discover(db, [source], lambda: 1001, [], scheduled=True) == 0
        assert db.total_changes == changes
        assert source_row(db) == (None, None, "Nenhum perfil ativo para a fonte")
        active = dict(other_source_profile, source_ids=["gupy"])
        assert _discover(db, [source], lambda: 1002, [active], scheduled=True) == 0
        assert source_row(db) == (1002, 1002, None)
        assert calls == [True]


GUPY = {
    "id": "gupy",
    "enabled": True,
    "structured": True,
    "interval_minutes": 360,
    "listing_url": "https://oralsin.gupy.io/",
    "allowed_domains": ["oralsin.gupy.io"],
}
PROFILE = {
    "id": "p",
    "enabled": True,
    "keywords": ["dentista"],
    "priority_keywords": [],
    "preferred_cities": ["Porto Alegre"],
    "accepted_modalities": [],
    "excluded_terms": [],
    "source_ids": [],
    "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
    "review_threshold": 40,
    "keep_threshold": 60,
    "notify_threshold": 85,
}


def source_row(db):
    return tuple(
        db.execute(
            "SELECT last_attempt,last_success,last_error FROM sources"
        ).fetchone()
    )


def test_partial_success_imports_and_failure_retries_sooner(tmp_path, monkeypatch):
    from discovery import DiscoveryError, structured

    report = {
        "collected_at": "2026-01-01T12:00:00+00:00",
        "map": {"board": "https://oralsin.gupy.io/"},
        "errors": [
            {
                "query": "consulta privada",
                "source_url": "https://oralsin.gupy.io/jobs/2?token=abc",
                "error": "Falha em https://oralsin.gupy.io/jobs/2?token=abc",
            }
        ],
        "jobs": [
            {
                "external_id": "1",
                "source_url": "https://oralsin.gupy.io/jobs/1",
                "role": "Dentista",
                "employer": "Oral Sin",
                "city": "Porto Alegre",
                "state": "RS",
            },
            # Discarded by normalize, which adds it to the errors.
            {"external_id": "2", "source_url": "https://oralsin.gupy.io/jobs/2"},
        ],
    }
    known = []

    def collect(source, profiles, known_urls):
        known.append(known_urls)
        if len(known) == 2:
            raise DiscoveryError("conteúdo de terceiros")
        return report

    monkeypatch.setattr(structured, "collect", collect)

    def run(now):
        return _discover(db, [GUPY], lambda: now, [PROFILE], scheduled=True)

    with closing(connect(tmp_path / "jobs.db")) as db:
        assert run(1000) == 0
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
        attempt, success, error = source_row(db)
        assert success >= attempt == 1000
        assert (
            error
            == "Coleta parcial, 2 falha(s): Falha em [url]; Vaga descartada por dados inválidos"
        )
        assert run(1000 + 900) == 0 and len(known) == 1
        # A full failure keeps the last success and is tried again in 15 minutes.
        failed = 1000 + 360 * 60
        assert run(failed) == 1
        assert source_row(db) == (failed, 1000, "DiscoveryError")
        assert run(failed + 899) == 0 and len(known) == 2
        report["errors"] = []
        report["jobs"].pop()
        report["collected_at"] = "2026-01-02T12:00:00+00:00"
        assert run(failed + 900) == 0
        assert source_row(db) == (failed + 900, failed + 900, None)
        assert known[0] == [] and known[2] == ["https://oralsin.gupy.io/jobs/1"]


def test_run_once_dispatches_structured_deliveries(tmp_path, monkeypatch):
    import integrations
    from cli.worker import run_once
    from discovery import structured
    from domain.config import profile_version
    from integrations.delivery import schedule

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "fake")
    sent = []
    monkeypatch.setattr(
        integrations, "notify", lambda job: sent.append(job["role"]) or "id"
    )

    def collect(source, *_):
        return {
            "collected_at": "2026-01-01T12:00:00+00:00",
            "map": {"board": source["listing_url"]},
            "jobs": [],
        }

    monkeypatch.setattr(structured, "collect", collect)
    with closing(connect(tmp_path / "jobs.db")) as db:
        job = {
            "source_id": "gupy",
            "source_url": "https://oralsin.gupy.io/jobs/1",
            "ingest_origin": "firecrawl",
            "last_seen_at": "2026-01-01T10:00:00+00:00",
            "role": "Dentista",
            "decision": "notify",
            "deadline": "2099-01-01",
            "profile_versions": {"p": profile_version(PROFILE)},
        }
        db.execute(
            "INSERT INTO jobs(identity_key,data) VALUES('k',?)", (json.dumps(job),)
        )
        assert schedule(db, 1, 1000)
        for _ in range(2):
            assert run_once(db, [GUPY], [PROFILE], lambda: 1000) == 0
        assert sent == ["Dentista"]


def test_diagnostic_keeps_only_messages_written_here(monkeypatch):
    from cli.worker import _diagnostic
    from discovery import DiscoveryError, _host, firecrawl, safe_scrape

    def fail(*_, **__):
        raise RuntimeError("Firecrawl HTTP 502")

    def caught(call):
        try:
            call()
        except (DiscoveryError, ValueError) as exc:
            return _diagnostic(exc)

    monkeypatch.setattr("discovery._target", lambda *_: "example.org")
    monkeypatch.setattr(firecrawl, "scrape", fail)
    assert (
        caught(lambda: safe_scrape("https://example.org/a?token=x", ["example.org"]))
        == "DiscoveryError: Falha ao coletar via Firecrawl: Firecrawl HTTP 502"
    )
    assert caught(lambda: _host("ftp://x", [])) == "DiscoveryError: URL inválida"
    assert caught(lambda: json.loads("segredo")) == "JSONDecodeError"
    assert caught(lambda: int("segredo")) == "ValueError"
