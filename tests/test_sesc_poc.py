import json
import socket

import pytest

from cli import sesc_poc
from integrations import firecrawl


@pytest.fixture(autouse=True)
def public_network(monkeypatch):
    from discovery import _last_request

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr("discovery.time.sleep", lambda _: None)
    monkeypatch.setattr("discovery.time.monotonic", lambda: 100)
    _last_request.clear()


def test_render_and_check_one_local_sesc_job(monkeypatch, tmp_path):
    output = tmp_path / "sesc.json"
    monkeypatch.setattr(sesc_poc, "OUTPUT", output)
    listing = """
    <a href="/vaga/vagas-disponiveis/1/2/3/4"><h3>Assistente</h3><h3>Porto Alegre</h3><h3>Senac</h3></a>
    <a href="/vaga/vagas-disponiveis/1/2/3/5"><h3>Professor</h3><h3>Canoas</h3><h3>SESC</h3></a>
    <a href="https://example.org/vaga/vagas-disponiveis/1/2/3/6"><h3>Outra</h3><h3>Porto Alegre</h3><h3>SESC</h3></a>
    <a href="/vaga/vagas-disponiveis/1/2/3/7"><h3>Caixa</h3><h3>Porto Alegre</h3><h3>SESC Centro</h3></a>
    """
    detail = """
    <h2>SESC Centro</h2><h3>Porto Alegre</h3><h2>Vaga PCD</h2>
    <h2>Código</h2><h3>123</h3><h2>Cargo</h2><h3>Caixa</h3>
    <h2>Cidade</h2><h3>Porto Alegre</h3><h2>Divulgação</h2><h3>17/12/2026</h3>
    <h2>Remuneração:</h2><h3>R$ 1.751,05</h3><h2>Horário:</h2><h3>Manhã<br>Tarde</h3>
    """

    def post(endpoint, payload):
        assert endpoint == "scrape"
        assert payload["formats"] == ["html"] and payload["waitFor"] == 5000
        url = payload["url"]
        assert url in (
            sesc_poc.LISTING,
            "https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1/2/3/7",
        )
        return {
            "metadata": {"url": url, "statusCode": 200},
            "html": listing if url == sesc_poc.LISTING else detail,
        }

    monkeypatch.setattr(
        firecrawl,
        "scrape",
        lambda url, **kw: post(
            "scrape", {"url": url, "formats": ["html"], "waitFor": kw["wait_for_ms"]}
        ),
    )
    assert sesc_poc.main() == 0
    report = json.loads(output.read_text())
    assert report["cards"] == 3 and report["sesc_porto_alegre"] == 1
    (job,) = report["jobs"]
    assert job["external_id"] == "123" and job["pcd_label"]
    assert job["remuneration"] == "R$ 1.751,05" and job["schedule"] == "Manhã Tarde"
    assert job["published_on"] == "2026-12-17" and job["requirements"] is None

    detail = detail.replace("Caixa", "Professor")
    assert sesc_poc.main() == 1
    listing = "<p>Carregando vagas</p>"
    assert sesc_poc.main() == 1
    assert json.loads(output.read_text()) == report


def test_paginated_listing_omits_incomplete_listed_urls(monkeypatch):
    listing = '<a rel="next" href="?page=2">Próxima</a><a href="/vaga/vagas-disponiveis/1/2/3/7"><h3>Caixa</h3><h3>Porto Alegre</h3><h3>SESC Centro</h3></a>'
    detail = "<h2>Cargo</h2><h3>Caixa</h3><h2>Cidade</h2><h3>Porto Alegre</h3><h2>SESC Centro</h2><h3>Porto Alegre</h3><h2>Código</h2><h3>7</h3>"
    monkeypatch.setattr(
        sesc_poc,
        "safe_scrape",
        lambda url, *a, **kw: {
            "metadata": {"url": url},
            "html": listing if url == sesc_poc.LISTING else detail,
        },
    )
    report = sesc_poc.collect(
        {
            "id": "sesc_rs",
            "listing_url": sesc_poc.LISTING,
            "allowed_domains": ["www.trabalhenosistema.com.br"],
        },
        [{"enabled": True, "source_ids": [], "keywords": ["Caixa"]}],
    )
    assert report["listing_complete"] is False
    assert "listed_urls" not in report


def test_failed_job_and_malformed_card_do_not_discard_the_others(monkeypatch):
    base = "https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1/2/3/"
    card = '<a href="{}"><h3>Caixa</h3><h3>Porto  Alegre</h3><h3>SESC Centro</h3></a>'
    listing = [card.format(base + "7"), card.format(base + "8")]
    detail = "<h2>Cargo</h2><h3>Caixa</h3><h2>Cidade</h2><h3>Porto Alegre</h3><h2>SESC Centro</h2><h3>Porto Alegre</h3><h2>Código</h2><h3>7</h3>"
    pages = {base + "7": detail, base + "8": "<h2>private</h2>"}
    monkeypatch.setattr(
        sesc_poc,
        "safe_scrape",
        lambda url, *a, **kw: {
            "metadata": {"url": url},
            "html": pages.get(url, "".join(listing)),
        },
    )
    source = {
        "id": "sesc_rs",
        "listing_url": sesc_poc.LISTING,
        "allowed_domains": ["www.trabalhenosistema.com.br"],
    }
    profiles = [{"enabled": True, "source_ids": [], "keywords": ["Caixa"]}]
    from discovery.structured import collect

    report = collect(source, profiles)
    assert [job["external_id"] for job in report["jobs"]] == ["7"]
    assert [e["source_url"] for e in report["errors"]] == [base + "8"]
    assert "private" not in str(report["errors"])
    # The job is still listed, so its failed detail does not make it missing.
    assert base + "8" in report["listed_urls"]

    listing.append(f'<a href="{base}9"><h3>Caixa</h3></a>')
    report = collect(source, profiles)
    assert len(report["errors"]) == 2
    assert "listed_urls" not in report

    pages[base + "7"] = pages[base + "8"]
    with pytest.raises(ValueError, match="Falha ao coletar"):
        collect(source, profiles)


def test_free_text_fields_do_not_discard_the_job(monkeypatch):
    from discovery.structured import collect
    from domain.normalize import normalize

    listing = '<a href="/vaga/vagas-disponiveis/1/2/3/7"><h3>Dentista</h3><h3>Porto Alegre</h3><h3>SESC Centro</h3></a>'
    detail = "<h2>Cargo</h2><h3>Dentista</h3><h2>Cidade</h2><h3>Porto Alegre</h3><h2>SESC Centro</h2><h3>Porto Alegre</h3><h2>Código</h2><h3>7</h3><h2>Divulgação</h2><h3>Imediata</h3><h2>Remuneração:</h2><h3>A combinar</h3>"
    monkeypatch.setattr(
        sesc_poc,
        "safe_scrape",
        lambda url, *a, **kw: {
            "metadata": {"url": url},
            "html": listing if url == sesc_poc.LISTING else detail,
        },
    )
    source = {
        "id": "sesc_rs",
        "listing_url": sesc_poc.LISTING,
        "allowed_domains": ["www.trabalhenosistema.com.br"],
    }
    profiles = [{"enabled": True, "source_ids": [], "keywords": ["Dentista"]}]
    report = collect(source, profiles)
    (job,) = normalize(report, [source])
    assert job["salary_brl"] is job["published_on"] is None
    assert [e["error"] for e in report["errors"]] == [
        "Campo opcional ignorado por valor inválido: data de publicação"
    ]
