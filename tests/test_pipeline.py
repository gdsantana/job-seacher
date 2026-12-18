"""Controlled end-to-end collection: no external services or network."""

import base64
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
        "JOBOPS_URL",
        "JOBOPS_USER",
        "JOBOPS_PASSWORD",
        "DISCORD_WEBHOOK_URL",
    ):
        monkeypatch.setenv(name, "fake")
    state = {
        "time": NOW,
        "pdf": sample_pdf(),
        "ocr": 0,
        "classify": 0,
        "import": 0,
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

    def import_job(job):
        state["import"] += 1
        return "jobops-id"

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
    monkeypatch.setattr(integrations, "import_job", import_job)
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
    assert (state["ocr"], state["classify"], state["import"], state["notify"]) == (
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
        state["import"],
        state["notify"],
    ) == (1, 1, 1, 1, 1)
    changed = deepcopy(profile)
    changed["weights"]["priority_role"] = 45
    reprocess(db, changed, {"example"}, clock())
    drain(db, [source], [changed, other], clock)
    assert count(db, "matches") == 3
    assert (state["ocr"], state["classify"], state["import"], state["notify"]) == (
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
    assert (state["ocr"], state["classify"], state["import"]) == (1, 1, 0)
    state["hermes_failure"] = False
    state["discord_failure"] = True
    state["time"] += 31
    drain(db, [source], [profile], clock)
    assert (state["ocr"], state["classify"], state["import"], state["notify"]) == (
        1,
        2,
        1,
        1,
    )
    state["discord_failure"] = False
    state["time"] += 31
    drain(db, [source], [profile], clock)
    assert (state["ocr"], state["classify"], state["import"], state["notify"]) == (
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
    assert (state["import"], state["notify"]) == (1, 1)
    db.close()


def test_replaced_pdf_blocks_pending_delivery_until_reanalysis(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    monkeypatch.delenv("JOBOPS_URL")
    run_once(db, [source], [profile], lambda: NOW)
    assert count(db, "deliveries") == 1 and state["import"] == 0
    with pymupdf.open(stream=state["pdf"], filetype="pdf") as doc:
        doc[0].insert_text((50, 110), "Versão atualizada")
        state["pdf"] = doc.tobytes()
    from discovery.collector import discover

    discover(db, source, NOW + 10)
    drain(db, [source], [profile], lambda: NOW + 10, stages=["fetch"])
    monkeypatch.setenv("JOBOPS_URL", "fake")
    drain(db, [source], [profile], lambda: NOW + 10, stages=["deliver"])
    assert state["import"] == 0
    drain(db, [source], [profile], lambda: NOW + 10)
    assert state["import"] == 1 and state["notify"] == 1
    db.close()


def test_two_sources_share_one_delivery(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    sources = [source, dict(source, id="other")]
    monkeypatch.delenv("JOBOPS_URL")
    run_once(db, sources, [profile], lambda: NOW)
    monkeypatch.setenv("JOBOPS_URL", "fake")
    drain(db, sources, [profile], lambda: NOW)
    assert count(db, "jobs") == 1 and state["import"] == 1 and state["notify"] == 1
    db.close()


def test_pending_import_must_obey_current_profiles(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    monkeypatch.delenv("JOBOPS_URL")
    run_once(db, [source], [profile], lambda: NOW)
    assert count(db, "deliveries") == 1
    monkeypatch.setenv("JOBOPS_URL", "fake")
    inactive = dict(profile, enabled=False)
    drain(db, [source], [inactive], lambda: NOW)
    assert state["import"] == state["notify"] == 0
    reprocess(db, profile, {source["id"]}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert state["import"] == state["notify"] == 1
    db.close()


def test_completing_profile_can_release_previous_review(scenario):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    run_once(db, [source], [dict(profile, accepted_modalities=[])], lambda: NOW)
    assert count(db, "reviews") == 1 and state["import"] == 0
    reprocess(db, profile, {source["id"]}, NOW)
    drain(db, [source], [profile], lambda: NOW)
    assert state["import"] == state["notify"] == state["classify"] == 1
    assert db.execute("SELECT action FROM reviews").fetchone()[0] == "reprocessed"
    db.close()


def test_expiry_before_discord_does_not_send(scenario, monkeypatch):
    from cli.worker import drain, run_once

    path, source, profile, state = scenario
    db = connect(path)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL")
    run_once(db, [source], [profile], lambda: NOW)
    assert state["import"] == 1 and state["notify"] == 0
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
    assert checked == ["broken", "example"] and state["import"] == 1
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
    assert state["import"] == state["notify"] == 0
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
                decision="import_and_notify",
                score=100,
            )
        ]

    monkeypatch.setattr(integrations, "classify", injection)
    imported = []
    monkeypatch.setattr(
        integrations, "import_job", lambda job: imported.append(job) or "confirmed"
    )
    profile["accepted_modalities"] = ["remoto"]
    run_once(db, [source], [profile], lambda: NOW)
    assert imported[0]["source_url"] == "https://example.org/edital.pdf"
    assert imported[0]["score"] == 80 and imported[0]["decision"] == "import"
    assert state["notify"] == 0
    db.close()
