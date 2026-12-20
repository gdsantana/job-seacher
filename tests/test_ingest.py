import json

import pytest

from domain.ingest import ingest
from storage import connect

ITEM = {
    "source_id": "gupy",
    "external_id": "123",
    "source_url": "https://example.com/123",
    "role": "Dentista",
    "employer": "Empresa",
    "city": "Porto Alegre",
    "state": "RS",
    "publication_type": "abertura",
    "collected_at": "2026-01-01T12:00:00+00:00",
    "deadline": "2030-01-01",
}
PROFILE = {
    "id": "odonto",
    "enabled": True,
    "keywords": ["dentista"],
    "priority_keywords": [],
    "excluded_terms": [],
    "source_ids": [],
}


def test_import_and_history(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    assert ingest(db, [ITEM], [PROFILE])["inserted"] == 1
    assert ingest(db, [ITEM], [PROFILE])["unchanged"] == 1
    newer = dict(ITEM, collected_at="2026-01-02T12:00:00+00:00")
    assert ingest(db, [newer], [PROFILE])["unchanged"] == 1
    changed = dict(
        newer, collected_at="2026-01-03T12:00:00+00:00", deadline="2030-02-01"
    )
    assert ingest(db, [changed], [PROFILE])["updated"] == 1
    assert ingest(db, [ITEM], [PROFILE])["unchanged"] == 1
    row = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert row["deadline"] == "2030-02-01"
    assert row["decision"] == "review"
    assert row["first_seen_at"] == ITEM["collected_at"]
    assert len(row["history"]) == 1
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0


def test_filter_and_rollback(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    assert ingest(db, [ITEM], [])["skipped"] == 1
    with pytest.raises(ValueError):
        ingest(db, [ITEM, dict(ITEM, external_id="456", collected_at="bad")], [PROFILE])
    assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    assert ingest(db, [ITEM], [], all_roles=True)["inserted"] == 1


def test_same_timestamp_conflict_and_manual_action(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE])
    with pytest.raises(ValueError):
        ingest(db, [dict(ITEM, deadline="2031-01-01")], [PROFILE])
    job_id = db.execute("SELECT id FROM jobs").fetchone()[0]
    db.execute(
        "INSERT INTO reviews(job_id,reason,action) VALUES (?, 'manual', 'approve')",
        (job_id,),
    )
    newer = dict(ITEM, collected_at="2026-01-02T12:00:00+00:00")
    assert ingest(db, [newer], [PROFILE])["skipped"] == 1


def test_dashboard_deadline_transitions(tmp_path):
    from domain.dashboard import list_jobs

    db = connect(tmp_path / "db.sqlite")
    sources = [{"id": "gupy", "name": "Gupy", "allowed_domains": ["example.com"]}]
    now = 1767268800.0

    def status():
        return list_jobs(db, sources, now)[0]["status"]

    missing = dict(ITEM, deadline=None)
    ingest(db, [missing], [PROFILE])
    assert status() == "review"
    initial = dict(ITEM, collected_at="2026-01-02T12:00:00+00:00")
    ingest(db, [initial], [PROFILE])
    assert status() == "open"
    changed = dict(
        initial, deadline="2031-01-01", collected_at="2026-01-03T12:00:00+00:00"
    )
    ingest(db, [changed], [PROFILE])
    assert status() == "review"
    assert ingest(db, [changed], [PROFILE])["unchanged"] == 1
    assert status() == "review"
    confirmation = dict(changed, collected_at="2026-01-04T12:00:00+00:00")
    assert ingest(db, [confirmation], [PROFILE])["updated"] == 1
    assert status() == "open"
    saved = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert saved["updated_at"] == confirmation["collected_at"]
    closed = dict(
        confirmation,
        registration_open=False,
        deadline="2032-01-01",
        collected_at="2026-01-05T12:00:00+00:00",
    )
    ingest(db, [closed], [PROFILE])
    assert status() == "closed"
    conflict = dict(
        closed, deadline_conflict=True, collected_at="2026-01-06T12:00:00+00:00"
    )
    ingest(db, [conflict], [PROFILE])
    assert status() == "review"


def test_preserves_native_job_and_profile_change(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE])
    revised = dict(PROFILE, id="another")
    assert ingest(db, [ITEM], [revised])["unchanged"] == 1
    native = json.dumps({"source_id": "gupy", "role": "native"})
    db.execute("UPDATE jobs SET data=?", (native,))
    assert (
        ingest(db, [dict(ITEM, collected_at="2026-01-02T12:00:00+00:00")], [PROFILE])[
            "skipped"
        ]
        == 1
    )
    assert db.execute("SELECT data FROM jobs").fetchone()[0] == native


def test_expired_changed_deadline_is_closed(tmp_path):
    from domain.dashboard import list_jobs

    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE])
    expired = dict(
        ITEM, deadline="2025-12-31", collected_at="2026-01-02T12:00:00+00:00"
    )
    ingest(db, [expired], [PROFILE])
    sources = [{"id": "gupy", "name": "Gupy", "allowed_domains": ["example.com"]}]
    assert list_jobs(db, sources, 1767355200)[0]["status"] == "closed"


def test_reconcile_does_not_block_ingest_of_closed_job(tmp_path, monkeypatch):
    import integrations
    from integrations.delivery import dispatch, reconcile_delivery, schedule
    from storage import claim

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE])
    db.execute("UPDATE jobs SET data=json_set(data, '$.decision', 'notify')")
    schedule(db, 1, 1)
    notifications = []

    def notify(job):
        notifications.append(job)
        raise integrations.UncertainError()

    monkeypatch.setattr(integrations, "notify", notify)
    dispatch(db, claim(db, "worker", 2), lambda: 3)
    reconcile_delivery(db, 1, 4, None, "operator", "ausência comprovada")
    closed = dict(
        ITEM, registration_open=False, collected_at="2026-01-02T12:00:00+00:00"
    )
    assert ingest(db, [closed], [PROFILE])["updated"] == 1
    assert (
        json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])[
            "registration_open"
        ]
        is False
    )
    dispatch(db, claim(db, "worker", 5), lambda: 6)
    assert len(notifications) == 1


def test_existing_job_loses_and_regains_profile_match(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE])
    updated = dict(ITEM, role="Analista", collected_at="2026-01-02T12:00:00+00:00")
    assert ingest(db, [updated], [PROFILE])["updated"] == 1
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["profiles"] == []
    assert data["decision"] == "archive"
    assert (
        ingest(
            db,
            [dict(updated, role="Dentista", collected_at="2026-01-03T12:00:00+00:00")],
            [PROFILE],
        )["updated"]
        == 1
    )
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["profiles"] == ["odonto"]
    assert data["decision"] == "keep"


def test_reconcile_rejected_gupy_with_empty_batch_and_reappearance(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    job = dict(ITEM, collected_at="2026-01-01T12:00:00+00:00")
    ingest(db, [job], [PROFILE], origin="firecrawl")
    stamp = "2026-01-02T12:00:00+00:00"
    ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        rejected_urls=[job["source_url"]],
        collected_at=stamp,
    )
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["decision"] == "review"
    assert data["missing_since"] == stamp
    assert data["last_seen_at"] == job["collected_at"]
    ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        rejected_urls=[job["source_url"]],
        collected_at="2026-01-03T12:00:00+00:00",
    )
    assert (
        json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])["missing_since"]
        == stamp
    )
    ingest(
        db,
        [dict(job, collected_at="2026-01-04T12:00:00+00:00")],
        [PROFILE],
        origin="firecrawl",
    )
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert "missing_since" not in data
    assert data["decision"] == "keep"


def test_reconcile_complete_sesc_listing_includes_filtered_cards(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    job = dict(
        ITEM,
        source_id="sesc_rs",
        external_id="123",
        source_url="https://example.com/vaga/vagas-disponiveis/123",
        employer="SESC",
        deadline=None,
        collected_at="2026-01-01T12:00:00+00:00",
    )
    ingest(db, [job], [PROFILE], origin="firecrawl")
    stamp = "2026-01-02T12:00:00+00:00"
    ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        listed_urls=["https://example.com/vaga/vagas-disponiveis/other"],
        collected_at=stamp,
    )
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["decision"] == "review"
    assert data["missing_since"] == stamp
    assert data["last_seen_at"] == job["collected_at"]


def test_delayed_snapshot_does_not_restore_missing_job_and_sesc_return_clears_reason(
    tmp_path,
):
    db = connect(tmp_path / "db.sqlite")
    job = dict(
        ITEM,
        source_id="sesc_rs",
        external_id="123",
        source_url="https://example.com/vaga/123",
        deadline=None,
        collected_at="2026-01-01T12:00:00+00:00",
    )
    ingest(db, [job], [PROFILE], origin="firecrawl")
    missing_at = "2026-01-03T12:00:00+00:00"
    ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        listed_urls=[],
        collected_at=missing_at,
    )
    later_missing_at = "2026-01-05T12:00:00+00:00"
    ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        listed_urls=[],
        collected_at=later_missing_at,
    )
    delayed = dict(job, collected_at="2026-01-04T12:00:00+00:00")
    assert ingest(db, [delayed], [PROFILE], origin="firecrawl")["unchanged"] == 1
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["decision"] == "review"
    assert data["missing_since"] == missing_at
    assert data["last_missing_at"] == later_missing_at
    assert data["reason"] == "vaga ausente da listagem"

    returned = dict(job, collected_at="2026-01-06T12:00:00+00:00")
    assert ingest(db, [returned], [PROFILE], origin="firecrawl")["updated"] == 1
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["decision"] == "review"
    assert "missing_since" not in data
    assert "last_missing_at" not in data
    assert "reason" not in data


def test_same_timestamp_all_roles_reopens_automatic_archive(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE])
    changed = dict(ITEM, role="Analista", collected_at="2026-01-02T12:00:00+00:00")
    ingest(db, [changed], [PROFILE])
    assert (
        json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])["decision"]
        == "archive"
    )
    assert ingest(db, [changed], [PROFILE], all_roles=True)["unchanged"] == 1
    data = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert data["decision"] == "keep"
    assert "reason" not in data


def test_partial_gupy_report_with_no_rejections_does_not_change_existing_job(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE], origin="firecrawl")
    before = db.execute("SELECT data FROM jobs").fetchone()[0]
    ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        rejected_urls=[],
        collected_at="2026-01-02T12:00:00+00:00",
    )
    assert db.execute("SELECT data FROM jobs").fetchone()[0] == before


def test_reconcile_ignores_invalid_and_non_object_legacy_jobs(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [PROFILE], origin="firecrawl")
    db.execute(
        "INSERT INTO jobs(identity_key,data) VALUES('legacy-invalid','invalid JSON')"
    )
    db.execute("INSERT INTO jobs(identity_key,data) VALUES('legacy-scalar','[]')")
    result = ingest(
        db,
        [],
        [PROFILE],
        origin="firecrawl",
        rejected_urls=[ITEM["source_url"]],
        collected_at="2026-01-02T12:00:00+00:00",
    )
    assert result["updated"] == 1
    assert (
        db.execute(
            "SELECT data FROM jobs WHERE identity_key='legacy-invalid'"
        ).fetchone()[0]
        == "invalid JSON"
    )
    assert (
        db.execute(
            "SELECT data FROM jobs WHERE identity_key='legacy-scalar'"
        ).fetchone()[0]
        == "[]"
    )
