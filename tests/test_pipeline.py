"""Controlled end-to-end collection: no external services or network."""

import base64
import json
from copy import deepcopy
from datetime import datetime

import pymupdf
import pytest

import discovery
import extraction
import integrations
from domain.analysis import reprocess
from storage import connect
from tests.fixtures.sample import sample_pdf
from tests.test_decision import JOB, PROFILE

NOW = datetime.fromisoformat("2026-12-18T10:00:00-03:00").timestamp()
SOURCE = {
    "id": "example",
    "enabled": True,
    "adapter": "firecrawl",
    "listing_url": "https://example.org/list",
    "allowed_domains": ["example.org"],
    "link_selector": "a.notice",
    "interval_minutes": 120,
}


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    for name in (
        "HERMES_URL",
        "HERMES_KEY",
        "HERMES_MODEL",
        "DISCORD_WEBHOOK_URL",
    ):
        monkeypatch.setenv(name, "fake")
    state = {
        "time": NOW,
        "pdf": sample_pdf(),
        "ocr": 0,
        "classify": 0,
        "notify": 0,
        "hermes_failure": False,
        "discord_failure": False,
        "retification": False,
    }
    profile = {**deepcopy(PROFILE), "id": "dentista", "source_ids": []}

    def get(endpoint, payload):
        assert endpoint == "scrape"
        url = payload["url"]
        listing = url.endswith("/list")
        meta = {
            "url": url,
            "statusCode": 200,
            "contentType": "text/html" if listing else "application/pdf",
        }
        if listing:
            return {
                "metadata": meta,
                "html": '<a class="notice" href="/edital.pdf">Edital</a>',
            }
        assert url == "https://example.org/edital.pdf" and payload["parsers"] == []
        return {"metadata": meta, "markdown": base64.b64encode(state["pdf"]).decode()}

    def ocr(page, deadline, clip):
        state["ocr"] += 1
        return (
            "A1, Cirurgião-dentista, Odontopediatria, Porto Alegre/RS, presencial, 20h"
        )

    def classify(pages, keywords):
        state["classify"] += 1
        if state["hermes_failure"]:
            raise integrations.RetryableError("temporary")
        item = deepcopy(JOB)
        item["evidence"][0]["text"] = (
            "Prefeitura Exemplo - Edital 42/2026 - abertura de processo seletivo"
        )
        item["evidence"][2]["text"] = "Inscrições de 10/12/2026 até 15/01/2027"
        if state["retification"]:
            item["publication_type"] = "retificacao"
            item["evidence"].append({"page": 1, "text": "Retificação"})
        return [item]

    def notify(job):
        state["notify"] += 1
        if state["discord_failure"]:
            raise integrations.RetryableError("temporary")
        return "discord-id"

    monkeypatch.setattr(discovery, "_target", lambda *_: None)
    monkeypatch.setattr(discovery.time, "sleep", lambda *_: None)
    monkeypatch.setattr(discovery.firecrawl, "_post", get)
    monkeypatch.setattr(extraction, "_ocr", ocr)
    monkeypatch.setattr(integrations, "classify", classify)
    monkeypatch.setattr(integrations, "notify", notify)
    return tmp_path / "collector.db", deepcopy(SOURCE), profile, state


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_restart_reprocess_and_two_profiles(scenario):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    clock = lambda: state["time"]
    other = {
        **deepcopy(profile),
        "id": "odontopediatria",
        "keywords": ["odontopediatria"],
    }
    db = connect(path)
    run_once(db, [source], [profile, other], clock)
    assert (count(db, "versions"), count(db, "jobs"), count(db, "matches")) == (1, 1, 2)
    assert (state["ocr"], state["classify"], count(db, "jobs"), state["notify"]) == (
        1,
        1,
        1,
        1,
    )
    db.close()
    db = connect(path)
    run_once(db, [source], [profile, other], clock)
    assert (
        count(db, "versions"),
        state["ocr"],
        state["classify"],
        count(db, "jobs"),
        state["notify"],
    ) == (1, 1, 1, 1, 1)
    changed = deepcopy(profile)
    changed["weights"]["priority_role"] = 45
    reprocess(db, changed, {"example"}, clock())
    drain(db, [source], [changed, other], clock)
    assert count(db, "matches") == 3
    assert (state["ocr"], state["classify"], count(db, "jobs"), state["notify"]) == (
        1,
        1,
        1,
        1,
    )
    db.close()


def test_retries_preserve_completed_steps(scenario):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    clock = lambda: state["time"]
    db = connect(path)
    state["hermes_failure"] = True
    run_once(db, [source], [profile], clock)
    assert (state["ocr"], state["classify"], count(db, "jobs")) == (1, 1, 0)
    state["hermes_failure"] = False
    state["discord_failure"] = True
    state["time"] += 31
    drain(db, [source], [profile], clock)
    assert (state["ocr"], state["classify"], count(db, "jobs"), state["notify"]) == (
        1,
        2,
        1,
        1,
    )
    state["discord_failure"] = False
    state["time"] += 31
    drain(db, [source], [profile], clock)
    assert (state["ocr"], state["classify"], count(db, "jobs"), state["notify"]) == (
        1,
        2,
        1,
        2,
    )
    db.close()


def test_retification_same_url_requires_review(scenario):
    from cli.worker import run_once

    path, source, profile, state = scenario
    clock = lambda: state["time"]
    db = connect(path)
    run_once(db, [source], [profile], clock)
    with pymupdf.open(stream=state["pdf"], filetype="pdf") as doc:
        doc[0].insert_text((50, 110), "Retificação")
        state["pdf"] = doc.tobytes()
    state["retification"] = True
    run_once(db, [source], [profile], clock)
    assert count(db, "versions") == 2
    assert count(db, "jobs") == 1
    assert (
        db.execute("SELECT count(*) FROM reviews WHERE action IS NULL").fetchone()[0]
        >= 1
    )
    assert (count(db, "jobs"), state["notify"]) == (1, 1)
    db.close()


def test_replaced_pdf_blocks_pending_delivery_until_reanalysis(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    run_once(db, [source], [profile], lambda: NOW)
    assert count(db, "deliveries") == 1 and state["notify"] == 0
    with pymupdf.open(stream=state["pdf"], filetype="pdf") as doc:
        doc[0].insert_text((50, 110), "Versão atualizada")
        state["pdf"] = doc.tobytes()
    from discovery.collector import discover

    discover(db, source, NOW + 10)
    drain(db, [source], [profile], lambda: NOW + 10, stages=["fetch"])
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "fake")
    drain(db, [source], [profile], lambda: NOW + 10, stages=["deliver"])
    assert state["notify"] == 0
    drain(db, [source], [profile], lambda: NOW + 10)
    assert count(db, "deliveries") == 1 and state["notify"] == 1
    db.close()


def test_two_sources_share_one_delivery(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    sources = [source, dict(source, id="other")]
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    run_once(db, sources, [profile], lambda: NOW)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "fake")
    drain(db, sources, [profile], lambda: NOW)
    assert (
        count(db, "jobs") == 1 and count(db, "deliveries") == 1 and state["notify"] == 1
    )
    db.close()


def test_pending_alert_must_obey_current_profiles(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    run_once(db, [source], [profile], lambda: NOW)
    assert count(db, "deliveries") == 1
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "fake")
    inactive = dict(profile, enabled=False)
    drain(db, [source], [inactive], lambda: NOW)
    assert state["notify"] == 0
    reprocess(db, profile, {source["id"]}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert state["notify"] == 1
    db.close()


def test_completing_profile_can_release_previous_review(scenario):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    run_once(db, [source], [dict(profile, preferred_cities=[])], lambda: NOW)
    assert count(db, "reviews") == 1 and state["notify"] == 0
    reprocess(db, profile, {source["id"]}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert state["notify"] == state["classify"] == 1
    assert db.execute("SELECT action FROM reviews").fetchone()[0] == "reprocessed"
    db.close()


def test_expiry_before_discord_does_not_send(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    run_once(db, [source], [profile], lambda: NOW)
    assert count(db, "jobs") == 1 and state["notify"] == 0
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "fake")
    drain(db, [source], [profile], lambda: NOW + 60 * 86400)
    assert state["notify"] == 0
    db.close()


def test_disabled_and_failing_sources_do_not_block_healthy(scenario, monkeypatch):
    from cli.worker import run_once
    from discovery import LayoutError, collector

    path, source, profile, state = scenario
    db = connect(path)
    checked = []
    discover = collector.discover

    def check(db, s, now):
        checked.append(s["id"])
        if s["id"] == "broken":
            raise LayoutError("secret")
        return discover(db, s, now)

    monkeypatch.setattr(collector, "discover", check)
    sources = [dict(source, id="broken"), dict(source, id="off", enabled=False), source]
    assert run_once(db, sources, [profile], lambda: NOW) == 1
    assert (
        checked == ["broken", "example"]
        and count(db, "jobs") == 1
        and state["notify"] == 1
    )
    error = db.execute("SELECT last_error FROM sources WHERE id='broken'").fetchone()[0]
    assert error == "LayoutError"
    db.close()


@pytest.mark.parametrize(
    "failure", ["unreadable", "city", "deadline", "json", "evidence"]
)
def test_bad_inputs_go_to_review_without_publication(scenario, monkeypatch, failure):
    from cli.review import list_pending
    from cli.worker import run_once

    path, source, profile, state = scenario
    db = connect(path)
    classify = integrations.classify

    def invalid(*args):
        raise ValueError("invalid input")

    def incomplete(pages, keywords):
        job = classify(pages, keywords)[0]
        if failure == "evidence":
            job["evidence"][0]["text"] = "trecho inventado"
        else:
            job[failure] = None
        return [job]

    if failure == "unreadable":
        monkeypatch.setattr(extraction, "_ocr", invalid)
    else:
        monkeypatch.setattr(
            integrations, "classify", invalid if failure == "json" else incomplete
        )
    run_once(db, [source], [profile], lambda: NOW)
    assert list_pending(db)
    assert state["notify"] == 0
    db.close()


def test_model_cannot_override_source_or_priority(scenario, monkeypatch):
    from cli.worker import run_once

    path, source, profile, state = scenario
    db = connect(path)
    classify = integrations.classify

    def injection(pages, keywords):
        job = classify(pages, keywords)[0]
        return [
            dict(
                job,
                source_url="https://wrong.example/",
                decision="notify",
                score=100,
            )
        ]

    monkeypatch.setattr(integrations, "classify", injection)
    profile["accepted_modalities"] = ["remoto"]
    run_once(db, [source], [profile], lambda: NOW)
    saved = json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])
    assert count(db, "deliveries") == 0
    assert saved["source_url"] == "https://example.org/edital.pdf"
    assert saved["score"] == 80 and saved["decision"] == "keep"
    assert state["notify"] == 0
    db.close()


def test_pipeline_job_is_available_from_read_only_api(scenario, monkeypatch):
    from cli.api import FIELDS, application
    from cli.worker import run_once
    from tests.test_api import request

    path, source, profile, state = scenario
    source["name"] = "Fonte Exemplo"
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    tasks_before = [tuple(row) for row in db.execute("SELECT * FROM tasks ORDER BY id")]
    calls_before = (state["ocr"], state["classify"], state["notify"])
    db.close()
    monkeypatch.setattr("cli.api.time.time", lambda: NOW)
    response = request(application(path, [source]))
    assert response["status"] == "200 OK"
    assert len(response["body"]["jobs"]) == 1
    job = response["body"]["jobs"][0]
    assert set(job) == set(FIELDS)
    assert (job["role"], job["employer"], job["city"], job["state"]) == (
        "Cirurgião-dentista",
        "Prefeitura Exemplo",
        "Porto Alegre",
        "RS",
    )
    assert job["source"] == "Fonte Exemplo"
    assert job["source_url"] == "https://example.org/edital.pdf"
    assert job["status"] == "open" and job["deadline"] == "2027-01-15"
    assert isinstance(job["note"], str)
    db = connect(path)
    assert [
        tuple(row) for row in db.execute("SELECT * FROM tasks ORDER BY id")
    ] == tasks_before
    assert (state["ocr"], state["classify"], state["notify"]) == calls_before
    db.close()


def job(db):
    return json.loads(db.execute("SELECT data FROM jobs").fetchone()[0])


def reviews(db):
    return [
        tuple(row)
        for row in db.execute("SELECT reason,action FROM reviews ORDER BY id")
    ]


def replace_page(state, number, text):
    """Publish a new PDF whose page has only this text."""
    with pymupdf.open(stream=state["pdf"], filetype="pdf") as doc:
        doc.delete_page(number - 1)
        doc.new_page(number - 1).insert_text((50, 80), text, fontsize=12)
        state["pdf"] = doc.tobytes()


def add_retification(state):
    with pymupdf.open(stream=state["pdf"], filetype="pdf") as doc:
        doc[0].insert_text((50, 110), "Retificação")
        state["pdf"] = doc.tobytes()
    state["retification"] = True


def answer(monkeypatch, **changes):
    """Make the model return the sample job with these changes."""
    original = integrations.classify

    def classify(pages, keywords):
        (item,) = original(pages, keywords)
        period = next(p["text"] for p in pages if p["page"] == 9)
        item["evidence"][2]["text"] = period.strip()
        return [{**item, **changes}]

    monkeypatch.setattr(integrations, "classify", classify)


def test_opening_date_releases_the_alert_without_a_new_analysis(scenario, monkeypatch):
    from cli.worker import run_once
    from domain.analysis import requeue_opened
    from storage import claim

    path, source, profile, state = scenario
    replace_page(state, 9, "Inscrições de 04/01/2027 até 15/01/2027")
    answer(monkeypatch)
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    assert reviews(db) == [("inscrições futuras", None)] and state["notify"] == 0
    before = datetime.fromisoformat("2027-01-03T23:59:59-03:00").timestamp()
    requeue_opened(db, before)
    assert claim(db, "w", before, stages=["analyze"]) is None
    calls = state["ocr"], state["classify"]
    opened = before + 1
    run_once(db, [source], [profile], lambda: opened)
    assert reviews(db) == [("inscrições futuras", "reprocessed")]
    assert state["notify"] == 1 and (state["ocr"], state["classify"]) == calls
    tasks = count(db, "tasks")
    requeue_opened(db, opened + 5)
    assert count(db, "tasks") == tasks
    db.close()


def test_requeue_opened_does_not_repeat_an_unresolved_job(scenario, monkeypatch):
    from cli.worker import run_once
    from domain.analysis import requeue_opened

    path, source, profile, state = scenario
    replace_page(state, 9, "Inscrições de 04/01/2027 até 15/01/2027")
    answer(monkeypatch)
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    later = NOW + 20 * 86400
    for step in range(3):
        requeue_opened(db, later + step)
        db.execute("UPDATE tasks SET state='completed' WHERE state='pending'")
    assert (
        db.execute("SELECT count(*) FROM tasks WHERE stage='analyze'").fetchone()[0]
        == 2
    )
    db.close()


def test_extended_deadline_can_be_approved_without_second_alert(scenario, monkeypatch):
    from cli.review import resolve
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    assert state["notify"] == 1
    replace_page(state, 9, "Inscrições de 10/12/2026 até 29/01/2027")
    answer(monkeypatch, deadline="2027-01-29")
    run_once(db, [source], [profile], lambda: NOW)
    # Reprocessing and a later edit keep a single review, waiting for a person.
    reprocess(db, profile, {"example"}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    replace_page(state, 2, "Anexo atualizado")
    run_once(db, [source], [profile], lambda: NOW)
    assert reviews(db) == [("Alteração de prazo ou publicação", None)]
    assert job(db)["decision"] == "review" and job(db)["manual_eligible"]
    resolve(db, 1, "approve", "Operador", "Prorrogado", NOW)
    assert (job(db)["decision"], job(db)["deadline"]) == ("keep", "2027-01-29")
    reprocess(db, profile, {"example"}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert state["notify"] == 1 and len(reviews(db)) == 1
    db.close()


def test_linked_retification_can_be_approved_and_stays_approved(scenario):
    from cli.review import resolve
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    add_retification(state)
    run_once(db, [source], [profile], lambda: NOW)
    assert job(db)["publication_type"] == "retificacao"
    resolve(db, 1, "approve", "Operador", "Conferida", NOW)
    for _ in range(2):
        assert job(db)["decision"] == "keep"
        assert job(db)["publication_type"] == "abertura"
        reprocess(db, profile, {"example"}, NOW)
        drain(db, [source], [profile], lambda: NOW)
    assert state["notify"] == 1 and reviews(db) == [
        ("Alteração de prazo ou publicação", "approve")
    ]
    db.close()


def test_original_notice_does_not_undo_a_separate_retification(scenario, monkeypatch):
    from cli.review import resolve
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    # The retification is another document, silent about the deadline.
    other = dict(source, id="other")
    add_retification(state)
    answer(monkeypatch, deadline=None)
    run_once(db, [other], [profile], lambda: NOW)
    assert job(db)["deadline"] == "2027-01-15"
    resolve(db, 1, "approve", "Operador", "Conferida", NOW)
    reprocess(db, profile, {"example", "other"}, NOW)
    drain(db, [source, other], [profile], lambda: NOW)
    assert job(db)["decision"] == "keep" and len(reviews(db)) == 1
    assert state["notify"] == 1
    db.close()


def test_unlinked_retification_cannot_be_approved(scenario):
    from cli.review import resolve
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    add_retification(state)
    run_once(db, [source], [profile], lambda: NOW)
    reprocess(db, profile, {"example"}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert job(db)["manual_eligible"] is False
    with pytest.raises(ValueError):
        resolve(db, 1, "approve", "Operador", "Conferida", NOW)
    db.close()


def test_notice_without_deadline_is_approved_once(scenario, monkeypatch):
    from cli.review import resolve
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    answer(monkeypatch, deadline=None)
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    assert reviews(db) == [("prazo ausente", None)]
    resolve(db, 1, "approve", "Operador", "Confirmado por telefone", NOW)
    reprocess(db, profile, {"example"}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert job(db)["decision"] == "keep" and state["notify"] == 0
    assert reviews(db) == [("prazo ausente", "approve")]
    db.close()


@pytest.mark.parametrize("useless", ["empty", "invalid"])
def test_useless_answer_is_asked_again_only_on_reprocess(
    scenario, monkeypatch, useless
):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    original = integrations.classify
    calls = []

    def classify(pages, keywords):
        calls.append(True)
        items = original(pages, keywords)
        if len(calls) > 1:
            return items
        return [] if useless == "empty" else [{**items[0], "city": "Canoas"}]

    monkeypatch.setattr(integrations, "classify", classify)
    db = connect(path)
    for _ in range(2):
        run_once(db, [source], [profile], lambda: NOW)
    assert len(calls) == 1 and count(db, "jobs") == 0
    ((reason, action),) = reviews(db)
    assert action is None
    assert ("Hermes" if useless == "empty" else "city sem evidência") in reason
    for _ in range(2):
        reprocess(db, profile, {"example"}, NOW)
        drain(db, [source], [profile], lambda: NOW)
    assert len(calls) == 2 and state["notify"] == 1
    assert reviews(db) == [(reason, "reprocessed")]
    db.close()


def test_malformed_model_output_is_retried_and_reopened(scenario):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    state["hermes_failure"] = True
    run_once(db, [source], [profile], lambda: NOW)
    for step in range(1, 8):
        drain(db, [source], [profile], lambda step=step: NOW + step * 3600)

    def analysis():
        return tuple(
            db.execute(
                "SELECT state,attempts,last_error FROM tasks WHERE stage='analyze'"
            ).fetchone()
        )

    assert state["classify"] == 5
    assert analysis() == ("review", 5, "RetryableError")
    state["hermes_failure"] = False
    run_once(db, [source], [profile], lambda: NOW + 9 * 3600)
    assert analysis()[:2] == ("completed", 1) and state["notify"] == 1
    db.close()


@pytest.mark.parametrize(("asked", "wait"), [(5, 30), (600, 600)])
def test_model_retry_respects_the_requested_wait(scenario, monkeypatch, asked, wait):
    from cli.worker import run_once

    path, source, profile, _ = scenario

    def busy(*_):
        raise integrations.RetryableError("ocupado", retry_after=float(asked))

    monkeypatch.setattr(integrations, "classify", busy)
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    task = db.execute("SELECT next_run FROM tasks WHERE stage='analyze'").fetchone()
    assert task[0] == NOW + wait
    db.close()


def test_partial_reading_without_hints_goes_to_review(scenario, monkeypatch):
    from cli.worker import run_once

    path, source, profile, state = scenario
    page = {"page": 1, "text": "Edital 42/2026", "method": "ocr_partial"}
    monkeypatch.setattr(extraction, "extract", lambda *_: [page])
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    assert reviews(db) == [("Leitura parcial do documento", None)]
    # A complete reading of the next version answers the question.
    page["method"] = "ocr"
    replace_page(state, 2, "Nova versão")
    run_once(db, [source], [profile], lambda: NOW)
    assert reviews(db) == [("Leitura parcial do documento", "reprocessed")]
    assert state["classify"] == 0
    db.close()


def test_job_under_an_older_identity_is_rekeyed(scenario):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    run_once(db, [source], [profile], lambda: NOW)
    stored = job(db)
    key = stored["identity_key"]
    stored.update(identity_key="old", employer="Prefeitura Municipal de Exemplo")
    db.execute("UPDATE jobs SET identity_key='old',data=?", (json.dumps(stored),))
    reprocess(db, profile, {"example"}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert count(db, "jobs") == 1 and state["notify"] == 1
    assert db.execute("SELECT identity_key FROM jobs").fetchone()[0] == key
    db.close()
