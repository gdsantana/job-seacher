import json

import pytest

import integrations
from integrations.delivery import dispatch, reconcile_delivery, schedule
from storage import claim, connect, recover_expired


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    db = connect(tmp_path / "db")
    job = {
        "source_id": "gupy",
        "identity_key": "key",
        "decision": "notify",
        "deadline": "2099-01-01",
    }
    db.execute(
        "INSERT INTO jobs(identity_key,data) VALUES (?,?)", ("key", json.dumps(job))
    )
    return db


def test_direct_alert_is_idempotent(context, monkeypatch):
    db = context
    calls = []
    monkeypatch.setattr(
        integrations, "notify", lambda job: calls.append("discord") or "message"
    )
    schedule(db, 1, 1)
    schedule(db, 1, 1)
    dispatch(db, claim(db, "worker", 2), lambda: 3)
    schedule(db, 1, 6)
    assert calls == ["discord"]
    assert claim(db, "worker", 7) is None
    assert (
        db.execute(
            "SELECT count(*) FROM deliveries WHERE state='confirmed'"
        ).fetchone()[0]
        == 1
    )


def test_uncertainty_and_reconcile(context, monkeypatch):
    db = context

    def lost(job):
        raise integrations.UncertainError()

    monkeypatch.setattr(integrations, "notify", lost)
    schedule(db, 1, 1)
    dispatch(db, claim(db, "worker", 2), lambda: 3)
    assert claim(db, "worker", 4) is None
    reconcile_delivery(db, 1, 5, "remote", "operator", "encontrado")
    assert (
        db.execute("SELECT state FROM deliveries WHERE channel='discord'").fetchone()[0]
        == "confirmed"
    )


def test_expired_send_and_missing_config(context, monkeypatch):
    db = context
    schedule(db, 1, 1)
    task = claim(db, "worker", 2, ttl=10)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    with pytest.raises(ValueError, match="Configuração ausente"):
        dispatch(db, task, lambda: 3)
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == "pending"
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org")

    def slow(job):
        recover_expired(db, 12)
        return "remote"

    monkeypatch.setattr(integrations, "notify", slow)
    with pytest.raises(ValueError):
        dispatch(
            db,
            task,
            lambda: (
                12
                if db.execute("SELECT state FROM tasks").fetchone()[0] == "uncertain"
                else 3
            ),
        )
    reconcile_delivery(db, 1, 13, None, "operator", "ausência comprovada")
    assert claim(db, "new", 13) is not None


def test_discord_confirmation_lost_only_reconciles_notification(context, monkeypatch):
    db = context
    calls = []

    def notify(job):
        calls.append("discord")
        raise integrations.UncertainError()

    monkeypatch.setattr(integrations, "notify", notify)
    schedule(db, 1, 1)
    dispatch(db, claim(db, "worker", 2), lambda: 3)
    assert claim(db, "worker", 6) is None
    reconcile_delivery(db, 1, 7, "observed-message", "operador", "encontrado no canal")
    schedule(db, 1, 8)
    assert claim(db, "worker", 9) is None
    assert calls == ["discord"]


def test_unknown_channel_cannot_be_sent_as_discord(context, monkeypatch):
    db = context
    schedule(db, 1, 1)
    db.execute("UPDATE deliveries SET channel='other'")
    monkeypatch.setattr(integrations, "notify", lambda *_: pytest.fail("not allowed"))
    with pytest.raises(ValueError, match="inválida"):
        dispatch(db, claim(db, "worker", 2), lambda: 3)
    assert db.execute("SELECT attempts FROM deliveries").fetchone()[0] == 0


def test_suspended_recommendation_requeues_only_after_fresh_approval(
    context, monkeypatch
):
    from domain.config import profile_version
    from domain.ingest import ingest

    db = context
    db.execute("DELETE FROM jobs")
    item = {
        "source_id": "gupy",
        "external_id": "one",
        "source_url": "https://example.org/job",
        "role": "Dentista",
        "employer": "Empresa",
        "city": "Porto Alegre",
        "state": "RS",
        "publication_type": "abertura",
        "collected_at": "2026-01-01T12:00:00+00:00",
        "deadline": "2030-01-01",
    }
    profile = {
        "id": "dentista",
        "enabled": True,
        "keywords": ["dentista"],
        "priority_keywords": [],
        "excluded_terms": [],
        "source_ids": [],
    }
    ingest(db, [item], [profile])
    approved = db.execute("SELECT data FROM jobs").fetchone()[0]
    versions = {"dentista": profile_version(profile)}
    schedule(db, 1, 1, approved_data=approved, approved_profiles=versions)
    task = claim(db, "worker", 2)
    changed = dict(
        item, deadline="2030-02-01", collected_at="2026-01-02T12:00:00+00:00"
    )
    ingest(db, [changed], [profile])
    dispatch(db, task, lambda: 3, profiles=[profile])
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == "review"
    confirmation = dict(changed, collected_at="2026-01-03T12:00:00+00:00")
    ingest(db, [confirmation], [profile])
    current = db.execute("SELECT data FROM jobs").fetchone()[0]
    assert schedule(db, 1, 6, approved_data=current, approved_profiles=versions)
    assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 1
    calls = []
    monkeypatch.setattr(integrations, "notify", lambda *_: calls.append(1) or "sent")
    dispatch(db, claim(db, "worker", 7), lambda: 8, profiles=[profile])
    assert calls == [1]
    assert db.execute("SELECT state FROM deliveries").fetchone()[0] == "confirmed"
    assert not schedule(db, 1, 9, approved_data=current, approved_profiles=versions)
