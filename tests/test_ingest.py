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
    # Score 85: retained without an alert unless a test lowers the threshold.
    "preferred_cities": ["Porto Alegre"],
    "accepted_modalities": [],
    "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
    "review_threshold": 40,
    "keep_threshold": 60,
    "notify_threshold": 90,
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
    assert ingest(db, [newer], [PROFILE])["unchanged"] == 1
    db.execute("UPDATE reviews SET action='archive'")
    assert (
        ingest(db, [dict(ITEM, collected_at="2026-01-03T12:00:00+00:00")], [PROFILE])[
            "skipped"
        ]
        == 1
    )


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
    assert data["reason"] == "prazo ausente"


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


ALERT = dict(PROFILE, notify_threshold=85)


def day(number, **fields):
    return dict(ITEM, collected_at=f"2026-01-{number:02}T12:00:00+00:00", **fields)


def stored(db):
    return json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])


def reviews(db):
    return [
        tuple(r) for r in db.execute("SELECT reason,action FROM reviews ORDER BY id")
    ]


def deliveries(db):
    return [
        tuple(r)
        for r in db.execute("SELECT state,attempts FROM deliveries ORDER BY id")
    ]


def test_collected_job_is_scored_and_scheduled_once(tmp_path):
    from domain.config import profile_version

    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [ALERT], origin="firecrawl")
    data = stored(db)
    assert (data["decision"], data["score"]) == ("notify", 85)
    assert "modalidade não informada" in data["reason"]
    assert data["profile_versions"] == {"odonto": profile_version(ALERT)}
    assert (
        data["identity_key"]
        == db.execute("SELECT identity_key FROM jobs").fetchone()[0]
    )
    assert data["manual_eligible"] is False
    assert ingest(db, [day(2)], [ALERT], origin="firecrawl")["unchanged"] == 1
    assert stored(db)["history"] == []
    assert deliveries(db) == [("pending", 0)]
    assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1


def test_offline_import_never_schedules_but_later_collection_does(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [ALERT])
    assert stored(db)["decision"] == "notify"
    assert deliveries(db) == []
    ingest(db, [day(2)], [ALERT], origin="firecrawl")
    assert deliveries(db) == [("pending", 0)]


def test_job_stored_before_scoring_is_upgraded_without_history(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [ALERT], origin="firecrawl")
    db.execute("DELETE FROM tasks")
    db.execute("DELETE FROM deliveries")
    data = stored(db)
    for field in (
        "score",
        "reason",
        "identity_key",
        "profile_versions",
        "manual_eligible",
    ):
        del data[field]
    data["decision"] = "keep"
    db.execute("UPDATE jobs SET data=?", (json.dumps(data),))
    assert ingest(db, [day(2)], [ALERT], origin="firecrawl")["unchanged"] == 1
    upgraded = stored(db)
    assert (upgraded["decision"], upgraded["score"]) == ("notify", 85)
    assert upgraded["history"] == []
    assert upgraded["updated_at"] == ITEM["collected_at"]
    assert deliveries(db) == [("pending", 0)]


def test_other_city_goes_to_review_and_low_score_is_archived_with_reason(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [dict(ITEM, city="Pelotas")], [ALERT], origin="firecrawl")
    data = stored(db)
    assert (data["decision"], data["score"]) == ("review", 55)
    assert data["manual_eligible"] is True
    assert reviews(db) == [(data["reason"], None)]
    strict = dict(ALERT, accepted_modalities=["presencial"])
    remote = day(2, city="Pelotas", modality="remoto")
    ingest(db, [remote], [strict], origin="firecrawl")
    data = stored(db)
    assert (data["decision"], data["score"]) == ("archive", 35)
    assert data["reason"].startswith("cargo +35")
    assert reviews(db)[0][1] == "reprocessed"
    assert deliveries(db) == []


def test_best_profile_decides(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    other = dict(ALERT, id="outra", preferred_cities=["Canoas"])
    ingest(db, [ITEM], [other, ALERT], origin="firecrawl")
    data = stored(db)
    assert data["decision"] == "notify" and data["profiles"] == ["outra", "odonto"]


def test_review_opens_once_and_closes_when_resolved(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    for number in (1, 2):
        ingest(db, [day(number, deadline=None)], [ALERT], origin="firecrawl")
    assert reviews(db) == [("prazo ausente", None)]
    assert stored(db)["manual_eligible"] is True and stored(db)["score"] == 85
    ingest(db, [day(3)], [ALERT], origin="firecrawl")
    row = db.execute("SELECT * FROM reviews").fetchone()
    assert (row["action"], row["author"]) == ("reprocessed", "job-searcher")
    assert row["acted_at"] and row["resolution"]
    assert deliveries(db) == [("pending", 0)]


def test_missing_job_opens_review_suspends_alert_and_recovers(tmp_path, monkeypatch):
    import integrations
    from integrations.delivery import dispatch
    from storage import claim

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    sent = []
    monkeypatch.setattr(integrations, "notify", lambda job: sent.append(1) or "id")
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [ITEM], [ALERT], origin="firecrawl")
    for number in (2, 3):
        ingest(
            db,
            [],
            [ALERT],
            origin="firecrawl",
            rejected_urls=[ITEM["source_url"]],
            collected_at=f"2026-01-{number:02}T12:00:00+00:00",
        )
    assert reviews(db) == [("vaga ausente da listagem", None)]
    now = 1767700000
    dispatch(db, claim(db, "w", now), lambda: now, [ALERT])
    assert sent == [] and deliveries(db) == [("review", 0)]
    ingest(db, [day(4)], [ALERT], origin="firecrawl")
    dispatch(db, claim(db, "w", now), lambda: now, [ALERT])
    ingest(db, [day(5)], [ALERT], origin="firecrawl")
    assert sent == [1] and deliveries(db) == [("confirmed", 1)]
    assert claim(db, "w", now) is None


def approve(db):
    """Same effect as `review approve`, which belongs to another module."""
    db.execute("UPDATE reviews SET action='approve' WHERE action IS NULL")
    db.execute("UPDATE jobs SET data=json_set(data,'$.decision','keep')")


def dashboard_status(db):
    from domain.dashboard import list_jobs

    sources = [{"id": "gupy", "name": "Gupy", "allowed_domains": ["example.com"]}]
    return list_jobs(db, sources, 1767268800.0)[0]["status"]


def test_approved_without_deadline_stays_approved_until_closed(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [day(1, deadline=None)], [ALERT], origin="firecrawl")
    approve(db)
    ingest(db, [day(2, deadline=None)], [ALERT], origin="firecrawl")
    data = stored(db)
    assert data["decision"] == "keep"
    assert data["last_seen_at"] == day(2)["collected_at"]
    assert reviews(db) == [("prazo ausente", "approve")]
    ingest(
        db,
        [day(3, deadline=None, registration_open=False)],
        [ALERT],
        origin="firecrawl",
    )
    assert stored(db)["registration_open"] is False
    assert dashboard_status(db) == "closed"
    assert len(reviews(db)) == 1 and deliveries(db) == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"deadline": "2031-01-01"}, "prazo alterado"),
        ({"deadline": None}, "prazo ausente"),
        ({"deadline": None, "deadline_conflict": True}, "prazo divergente"),
    ],
)
def test_approved_job_returns_to_review_when_its_deadline_changes(
    tmp_path, change, reason
):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [dict(ITEM, city="Pelotas")], [ALERT], origin="firecrawl")
    approve(db)
    assert dashboard_status(db) == "open"
    # The new fact is not confirmed by merely being collected again.
    for number in (2, 3):
        ingest(db, [day(number, city="Pelotas", **change)], [ALERT], origin="firecrawl")
        data = stored(db)
        assert (data["decision"], data["reason"]) == ("review", reason)
        assert data["manual_eligible"] is True
        assert dashboard_status(db) == "review"
    assert reviews(db)[1:] == [(reason, None)]
    approve(db)
    ingest(db, [day(4, city="Pelotas", **change)], [ALERT], origin="firecrawl")
    assert stored(db)["decision"] == "keep"
    assert len(reviews(db)) == 2 and deliveries(db) == []


def test_approved_job_returns_to_its_approval_when_deadline_is_restored(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [dict(ITEM, city="Pelotas")], [ALERT], origin="firecrawl")
    approve(db)
    ingest(db, [day(2, city="Pelotas", deadline=None)], [ALERT], origin="firecrawl")
    ingest(db, [day(3, city="Pelotas")], [ALERT], origin="firecrawl")
    assert stored(db)["decision"] == "keep"
    assert "approved_terms" not in stored(db)
    assert reviews(db)[1] == ("prazo ausente", "reprocessed")


def test_change_after_alert_and_approval_never_alerts_again(tmp_path, monkeypatch):
    import integrations
    from integrations.delivery import dispatch
    from storage import claim

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    sent = []
    monkeypatch.setattr(integrations, "notify", lambda job: sent.append(1) or "id")
    db = connect(tmp_path / "db.sqlite")
    now = 1767700000
    ingest(db, [ITEM], [ALERT], origin="firecrawl")
    dispatch(db, claim(db, "w", now), lambda: now, [ALERT])
    changed = {"deadline": "2031-01-01"}
    ingest(db, [day(2, **changed)], [ALERT], origin="firecrawl")
    approve(db)
    ingest(db, [day(3, **changed)], [ALERT], origin="firecrawl")
    ingest(db, [day(4, deadline="2032-01-01")], [ALERT], origin="firecrawl")
    approve(db)
    ingest(db, [day(5, deadline="2032-01-01")], [ALERT], origin="firecrawl")
    assert sent == [1] and claim(db, "w", now) is None


def test_missing_approved_job_asks_once_and_respects_new_approval(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    ingest(db, [day(1, deadline=None)], [ALERT], origin="firecrawl")
    approve(db)

    def missing(number):
        ingest(
            db,
            [],
            [ALERT],
            origin="firecrawl",
            rejected_urls=[ITEM["source_url"]],
            collected_at=f"2026-01-{number:02}T12:00:00+00:00",
        )

    missing(2)
    missing(3)
    assert reviews(db)[1:] == [("vaga ausente da listagem", None)]
    approve(db)
    missing(4)
    assert stored(db)["decision"] == "keep" and len(reviews(db)) == 2
    assert stored(db)["last_missing_at"].startswith("2026-01-04")


def test_open_urls_lists_least_recently_checked_open_jobs(tmp_path):
    from domain.ingest import open_urls

    db = connect(tmp_path / "db.sqlite")
    jobs = [
        day(n, external_id=str(n), source_url=f"https://example.com/{n}")
        for n in (3, 1, 2, 4)
    ]
    jobs[3]["registration_open"] = False
    ingest(db, jobs, [ALERT], origin="firecrawl")
    db.execute(
        "INSERT INTO reviews(job_id,reason,action) SELECT id,'x','archive' FROM jobs "
        "WHERE json_extract(data,'$.external_id')='2'"
    )
    assert open_urls(db, "gupy", 1767268800) == [
        "https://example.com/1",
        "https://example.com/3",
    ]
    assert open_urls(db, "gupy", 1999999999) == []


def test_notice_stored_under_older_identity_is_not_duplicated(tmp_path):
    db = connect(tmp_path / "db.sqlite")
    notice = {
        "source_id": "prefeitura_poa",
        "notice_id": "044/2026",
        "role_code": "CP 871",
    }

    def collected(number):
        # Notices have no portal ID.
        item = day(number, **notice)
        del item["external_id"]
        return ingest(db, [item], [ALERT], origin="firecrawl")

    collected(1)
    db.execute(
        "UPDATE jobs SET identity_key='old',data=json_set(data,'$.identity_key','old')"
    )
    assert collected(2)["unchanged"] == 1
    ((key, data),) = db.execute("SELECT identity_key,data FROM jobs").fetchall()
    assert key == json.loads(data)["identity_key"] != "old"
    assert deliveries(db) == [("pending", 0)]
