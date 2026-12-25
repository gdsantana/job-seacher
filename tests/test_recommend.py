import json
import sqlite3

import pytest

import integrations
from cli.recommend import _priority, run


def test_recommend_rejects_invalid_response(monkeypatch):
    for name in ("HERMES_MODEL", "HERMES_URL", "HERMES_KEY"):
        monkeypatch.setenv(name, "test")
    monkeypatch.setattr(
        integrations,
        "_post",
        lambda *a, **kw: {
            "choices": [
                {"finish_reason": "stop", "message": {"content": '{"ids": [1]}'}}
            ]
        },
    )
    with pytest.raises(ValueError, match="inválida"):
        integrations.recommend([], {})


def test_missing_database_is_not_created(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(sqlite3.OperationalError):
        run(path, [], [{"id": "x", "enabled": True}], "x")
    assert not path.exists()


def test_offline_priority_is_deterministic():
    profile = {
        "excluded_terms": [],
        "keywords": ["dentista"],
        "priority_keywords": ["dentista"],
        "preferred_cities": ["Porto Alegre"],
        "accepted_modalities": ["presencial"],
        "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
        "review_threshold": 40,
        "keep_threshold": 60,
        "notify_threshold": 85,
    }
    job = {"role": "Dentista", "city": "Porto Alegre", "modality": "presencial"}
    assert _priority(job, profile)
    job["modality"] = "remoto"
    assert not _priority(job, profile)


@pytest.fixture
def ranking(tmp_path, monkeypatch):
    from storage import connect

    path = tmp_path / "jobs.db"
    db = connect(path)
    profile = {
        "id": "p",
        "enabled": True,
        "source_ids": [],
        "excluded_terms": [],
        "keywords": ["dentista"],
        "priority_keywords": ["dentista"],
        "preferred_cities": ["Porto Alegre"],
        "accepted_modalities": ["presencial"],
        "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
        "review_threshold": 40,
        "keep_threshold": 60,
        "notify_threshold": 85,
    }
    source = {
        "id": "s",
        "enabled": True,
        "name": "Fonte",
        "allowed_domains": ["example.org"],
    }
    job = {
        "source_id": "s",
        "profiles": ["p"],
        "ingest_origin": "offline",
        "decision": "keep",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "modality": "presencial",
        "deadline": "2099-01-01",
        "publication_type": "abertura",
        "source_url": "https://example.org/vaga",
    }
    db.execute(
        "INSERT INTO jobs(identity_key,data) VALUES (?,?)", ("key", json.dumps(job))
    )
    monkeypatch.setattr(integrations, "recommend", lambda jobs, preferences: ["1"])
    monkeypatch.setattr(
        integrations, "notify", lambda *_: pytest.fail("envio inesperado")
    )
    return path, db, [source], [profile], job


def test_read_only_and_duplicate_ids(ranking, monkeypatch, capsys):
    path, db, sources, profiles, _ = ranking
    before = db.execute("SELECT data FROM jobs").fetchone()[0]
    assert run(path, sources, profiles, "p") == 0
    assert json.loads(capsys.readouterr().out)["recomendacoes"][0]["id"] == "1"
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 0
    assert db.execute("SELECT data FROM jobs").fetchone()[0] == before
    monkeypatch.setattr(integrations, "recommend", lambda *_: ["1", "1"])
    with pytest.raises(ValueError):
        run(path, sources, profiles, "p", queue_discord=True)
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0


@pytest.mark.parametrize("role", ["Professor", "Dentista com exclusão"])
def test_stale_profile_membership_is_revalidated_before_hermes(
    ranking, monkeypatch, capsys, role
):
    path, db, sources, profiles, job = ranking
    job["role"] = role
    if role.endswith("exclusão"):
        profiles[0]["excluded_terms"] = ["exclusão"]
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    monkeypatch.setattr(
        integrations,
        "recommend",
        lambda *_: pytest.fail("Hermes não deveria ser chamado"),
    )

    run(path, sources, profiles, "p", queue_discord=True)

    assert json.loads(capsys.readouterr().out) == {
        "recomendacoes": [],
        "enfileiradas": [],
    }
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0


def test_current_filter_and_other_valid_profiles_are_preserved(ranking, monkeypatch):
    path, db, sources, profiles, job = ranking
    other = dict(profiles[0], id="other", keywords=["hospital"])
    job["profiles"] = ["p", "other"]
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    profiles.append(other)
    monkeypatch.setattr(integrations, "recommend", lambda jobs, _: [jobs[0]["id"]])

    run(path, sources, profiles, "p")

    assert json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])[
        "profiles"
    ] == [
        "p",
        "other",
    ]


def test_unassociated_all_roles_job_is_not_sent_to_hermes(ranking, monkeypatch, capsys):
    path, db, sources, profiles, job = ranking
    job["profiles"] = []
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    monkeypatch.setattr(
        integrations,
        "recommend",
        lambda *_: pytest.fail("vaga sem associação não deve ser enviada"),
    )

    run(path, sources, profiles, "p")

    assert json.loads(capsys.readouterr().out) == {"recomendacoes": []}


def test_queue_dispatch_and_reingestion(ranking, monkeypatch):
    import time

    from integrations.delivery import dispatch
    from storage import claim

    path, db, sources, profiles, job = ranking
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    assert run(path, sources, profiles, "p", queue_discord=True) == 0
    assert run(path, sources, profiles, "p", queue_discord=True) == 0
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
    job["role"] = "Dentista atualizado"
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    now = time.time()
    dispatch(db, claim(db, "worker", now), lambda: now + 1, profiles)
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == "review"


def test_changed_during_ranking_is_not_queued(ranking, monkeypatch):
    path, db, sources, profiles, job = ranking

    def change(*_):
        job["city"] = "Outra cidade"
        db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
        return ["1"]

    monkeypatch.setattr(integrations, "recommend", change)
    run(path, sources, profiles, "p", queue_discord=True)
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0


def test_queued_offline_delivery_sent_once(ranking, monkeypatch):
    import time

    from integrations.delivery import dispatch
    from storage import claim

    path, db, sources, profiles, _ = ranking
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    sent = []
    monkeypatch.setattr(
        integrations, "notify", lambda job: sent.append(job["role"]) or "remote-id"
    )
    run(path, sources, profiles, "p", queue_discord=True)
    now = time.time()
    dispatch(db, claim(db, "worker", now), lambda: now + 1, profiles)
    run(path, sources, profiles, "p", queue_discord=True)
    assert sent == ["Dentista"]
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == "confirmed"
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1


def test_worker_revalidates_explicit_delivery_against_current_source(
    ranking, monkeypatch
):
    import time

    from cli.worker import drain

    path, db, sources, profiles, _ = ranking
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    sent = []
    monkeypatch.setattr(
        integrations, "notify", lambda job: sent.append(job["role"]) or "remote"
    )
    assert run(path, sources, profiles, "p", queue_discord=True) == 0

    sources[0]["allowed_domains"] = ["other.org"]
    drain(db, sources, profiles, time.time, stages=["deliver"])
    assert sent == []
    assert db.execute("SELECT state, attempts FROM deliveries").fetchone()[:] == (
        "review",
        0,
    )

    sources[0]["allowed_domains"] = ["example.org"]
    assert run(path, sources, profiles, "p", queue_discord=True) == 0
    drain(db, sources, profiles, time.time, stages=["deliver"])
    assert sent == ["Dentista"]
    assert db.execute("SELECT state, attempts FROM deliveries").fetchone()[:] == (
        "confirmed",
        1,
    )


def test_real_client_payload_and_untrusted_response(ranking, monkeypatch):
    path, _, sources, profiles, _ = ranking
    monkeypatch.undo()
    for name in ("HERMES_MODEL", "HERMES_URL", "HERMES_KEY"):
        monkeypatch.setenv(name, "test")
    captured = []

    def post(_url, payload, _headers, *, write, **_):
        assert not write
        captured.append(payload)
        return {
            "choices": [
                {"finish_reason": "stop", "message": {"content": '{"ids":["1"]}'}}
            ]
        }

    monkeypatch.setattr(integrations, "_post", post)
    run(path, sources, profiles, "p")
    data = captured[0]["messages"][1]["content"]
    assert "https://" not in data
    assert "source_url" not in data
    assert "ingest_origin" not in data
    assert "decision" not in data
    monkeypatch.setattr(
        integrations,
        "_post",
        lambda *a, **k: {
            "choices": [
                {"finish_reason": "stop", "message": {"content": "invalid json"}}
            ]
        },
    )
    with pytest.raises(ValueError):
        run(path, sources, profiles, "p")
    monkeypatch.setattr(
        integrations,
        "_post",
        lambda *a, **k: {
            "choices": [
                {"finish_reason": "stop", "message": {"content": '{"ids":["999"]}'}}
            ]
        },
    )
    with pytest.raises(ValueError):
        run(path, sources, profiles, "p")


def test_enqueued_ids_and_missing_profiles(ranking, monkeypatch, capsys):
    import time

    from integrations.delivery import dispatch
    from storage import claim

    path, db, sources, profiles, _ = ranking
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    run(path, sources, profiles, "p", queue_discord=True)
    assert json.loads(capsys.readouterr().out)["enfileiradas"] == ["1"]
    run(path, sources, profiles, "p", queue_discord=True)
    assert json.loads(capsys.readouterr().out)["enfileiradas"] == []
    now = time.time()
    dispatch(db, claim(db, "worker", now), lambda: now + 1)
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == "review"


def test_incomplete_profile_and_no_candidates_report_empty_queue(ranking, capsys):
    path, db, sources, profiles, job = ranking
    profiles[0]["accepted_modalities"] = []
    cities = profiles[0].pop("preferred_cities")
    run(path, sources, profiles, "p", queue_discord=True)
    assert json.loads(capsys.readouterr().out)["enfileiradas"] == []
    profiles[0]["preferred_cities"] = cities
    run(path, sources, profiles, "p", queue_discord=True)
    assert json.loads(capsys.readouterr().out)["enfileiradas"] == ["1"]
    job["registration_open"] = False
    db.execute("UPDATE jobs SET data=?", (json.dumps(job),))
    run(path, sources, profiles, "p", queue_discord=True)
    assert json.loads(capsys.readouterr().out) == {
        "recomendacoes": [],
        "enfileiradas": [],
    }


@pytest.mark.parametrize("changed", [False, True])
def test_real_reingestion_before_dispatch(ranking, monkeypatch, changed):
    import time

    from domain.ingest import ingest
    from integrations.delivery import dispatch
    from storage import claim

    path, db, _, profiles, _ = ranking
    db.execute("DELETE FROM jobs")
    source = {
        "id": "gupy",
        "enabled": True,
        "name": "Gupy",
        "allowed_domains": ["example.org"],
    }
    item = {
        "source_id": "gupy",
        "external_id": "123",
        "source_url": "https://example.org/vaga",
        "role": "Dentista",
        "employer": "Hospital",
        "city": "Porto Alegre",
        "state": "RS",
        "modality": "presencial",
        "deadline": "2099-01-01",
        "publication_type": "abertura",
        "collected_at": "2026-01-01T12:00:00+00:00",
    }
    assert ingest(db, [item], profiles)["inserted"] == 1
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    sent = []
    monkeypatch.setattr(
        integrations, "notify", lambda job: sent.append(job["role"]) or "remote"
    )
    run(path, [source], profiles, "p", queue_discord=True)
    newer = dict(item, collected_at="2026-01-02T12:00:00+00:00")
    if changed:
        newer["role"] = "Dentista atualizado"
    ingest(db, [newer], profiles)
    now = time.time()
    dispatch(db, claim(db, "worker", now), lambda: now + 1, profiles)
    assert sent == ([] if changed else ["Dentista"])
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == (
        "review" if changed else "confirmed"
    )
