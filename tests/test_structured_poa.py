import pytest

from discovery import poa
from domain.normalize import normalize

SOURCE = {
    "id": "prefeitura_poa",
    "notice_url": "https://example.org/edital.pdf",
    "schedule_url": "https://example.org/cronograma.pdf",
    "allowed_domains": ["example.org"],
}
PROFILE = {"enabled": True, "source_ids": [], "keywords": ["Dentista"]}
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
    with pytest.raises(ValueError, match="Falha ao coletar"):
        poa.collect(SOURCE, [PROFILE])
