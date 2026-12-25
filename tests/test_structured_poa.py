from datetime import datetime

import pytest

from discovery import DiscoveryError, LayoutError, poa
from domain.dashboard import list_jobs
from domain.decision import TZ
from domain.ingest import ingest
from domain.normalize import normalize
from storage import connect

SOURCE = {
    "id": "prefeitura_poa",
    "notice_url": "https://example.org/edital.pdf",
    "schedule_url": "https://example.org/cronograma.pdf",
    "allowed_domains": ["example.org"],
}
PROFILE = {
    "id": "odonto",
    "enabled": True,
    "source_ids": [],
    "keywords": ["Dentista"],
    "preferred_cities": ["Porto Alegre"],
    "accepted_modalities": [],
    "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
    "review_threshold": 40,
    "keep_threshold": 60,
    "notify_threshold": 85,
}
NOTICE = [
    {
        "page": 1,
        "text": "PROCESSO Nº 123.456 EDITAL DE ABERTURA Nº 001/2026 Prefeitura Municipal de Porto Alegre/RS",
    },
    {
        "page": 2,
        "text": "Odontologia; e Registro CP 901 Cirurgião-Dentista 1 + C.R. CRO/RS",
    },
    {
        "page": 4,
        "text": "vencimento básico inicial correspondente à carga horária de 30 horas, no valor de R$ 2.000,00",
    },
    {"page": 5, "text": "30 horas R$ 2.000,00 - R$ 1.000,00 R$ 500,00 R$ 3.500,00"},
]
SCHEDULE = [
    {
        "page": 1,
        "text": "PROCESSO Nº 123.456 EDITAL DE RETIFICAÇÃO 002/2026 CONCURSOS PÚBLICOS Nº 900 A 902 CIRURGIÃO-DENTISTA Período de inscrições pela internet, encerram-se às 17h em 01/06 a 23/06/2026",
    }
]


def test_collect_and_normalize(monkeypatch):
    calls = []

    class Adapter:
        def __init__(self, source):
            pass

        def fetch(self, reference):
            calls.append(reference["url"])
            return {
                "content": reference["url"].encode(),
                "content_type": "application/pdf",
            }

    monkeypatch.setattr(poa, "FirecrawlAdapter", Adapter)
    monkeypatch.setattr(
        poa,
        "extract",
        lambda content, _: (
            NOTICE if content.decode() == SOURCE["notice_url"] else SCHEDULE
        ),
    )
    report = poa.collect(SOURCE, [PROFILE])
    job = normalize(report, [SOURCE])[0]
    assert calls == [SOURCE["notice_url"], SOURCE["schedule_url"]]
    assert (job["role_code"], job["salary_brl"], job["deadline"]) == (
        "CP 901",
        2000.0,
        "2026-06-23T17:00:00-03:00",
    )
    assert job["registration_start"] == "2026-06-01"


def test_registration_range_rollover_and_invalid():
    assert poa._registration_dates("31/12", "02/01/2027") == (
        "2026-12-31",
        "2027-01-02",
    )
    with pytest.raises(ValueError):
        poa._registration_dates("31/12/2027", "02/01/2027")


def test_future_registration_transitions_without_recollection(monkeypatch, tmp_path):
    profile = {**PROFILE, "id": "p"}
    schedule = [
        {
            "page": 1,
            "text": SCHEDULE[0]["text"]
            .replace("2026", "2099")
            .replace("01/06", "01/06"),
        }
    ]

    class Adapter:
        def __init__(self, source):
            pass

        def fetch(self, reference):
            return {
                "content": reference["url"].encode(),
                "content_type": "application/pdf",
            }

    monkeypatch.setattr(poa, "FirecrawlAdapter", Adapter)
    monkeypatch.setattr(
        poa,
        "extract",
        lambda content, _: (
            NOTICE if content.decode() == SOURCE["notice_url"] else schedule
        ),
    )
    report = poa.collect(SOURCE, [profile])
    item = normalize(report, [SOURCE])[0]
    assert item["registration_open"] is None
    db = connect(tmp_path / "poa.sqlite")
    ingest(db, [item], [profile])
    source = [{**SOURCE, "name": "Prefeitura", "enabled": True}]
    status = lambda at: list_jobs(
        db, source, datetime.fromisoformat(at).replace(tzinfo=TZ).timestamp()
    )[0]["status"]
    assert status("2099-05-31T12:00:00") == "review"
    assert status("2099-06-01T12:00:00") == "open"
    assert status("2099-06-24T12:00:00") == "closed"


def test_inactive_avoids_fetch(monkeypatch):
    monkeypatch.setattr(
        poa, "FirecrawlAdapter", lambda _: pytest.fail("unexpected fetch")
    )
    assert poa.collect(SOURCE, [{**PROFILE, "enabled": False}])["opportunities"] == []


def test_mismatched_process_fails(monkeypatch):
    class Adapter:
        def __init__(self, source):
            pass

        def fetch(self, reference):
            return {
                "content": reference["url"].encode(),
                "content_type": "application/pdf",
            }

    monkeypatch.setattr(poa, "FirecrawlAdapter", Adapter)
    monkeypatch.setattr(
        poa,
        "extract",
        lambda content, _: (
            NOTICE
            if content.decode() == SOURCE["notice_url"]
            else [
                {"page": 1, "text": SCHEDULE[0]["text"].replace("123.456", "999.999")}
            ]
        ),
    )
    with pytest.raises(LayoutError, match="não reconhecido"):
        poa.collect(SOURCE, [PROFILE])


@pytest.mark.parametrize("failure", ["erro", "página HTML"])
def test_fetch_failure_is_not_reported_as_layout(monkeypatch, failure):
    class Adapter:
        def __init__(self, source):
            pass

        def fetch(self, reference):
            if failure == "erro":
                raise DiscoveryError("Falha ao coletar via Firecrawl")
            return {"content": b"", "content_type": "text/markdown"}

    monkeypatch.setattr(poa, "FirecrawlAdapter", Adapter)
    with pytest.raises(DiscoveryError) as caught:
        poa.collect(SOURCE, [PROFILE])
    assert not isinstance(caught.value, LayoutError)
    assert "Layout" not in str(caught.value)
