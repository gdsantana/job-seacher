import socket

import pytest


@pytest.fixture(autouse=True)
def public_network(monkeypatch):
    from discovery import _last_request

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr("discovery.time.sleep", lambda _: None)
    monkeypatch.setattr("discovery.time.monotonic", lambda: 100)
    _last_request.clear()


from discovery.structured import collect
from domain.normalize import normalize


def test_gupy_allowlist_and_partial_error(monkeypatch):
    from cli import firecrawl_poc as poc

    source = {
        "id": "gupy",
        "listing_url": poc.BOARD,
        "allowed_domains": ["oralsin.gupy.io"],
    }
    profiles = [
        {
            "enabled": True,
            "source_ids": [],
            "keywords": ["dentista"],
            "preferred_cities": ["Canoas"],
        }
    ]
    monkeypatch.setattr(poc.firecrawl, "map_site", lambda _: [])
    monkeypatch.setattr(
        poc.firecrawl, "search", lambda *_: ["https://evil.gupy.io/jobs/1"]
    )
    monkeypatch.setattr(
        poc.firecrawl, "scrape", lambda _: pytest.fail("disallowed scrape")
    )
    assert normalize(collect(source, profiles), [source]) == []
    monkeypatch.setattr(
        poc.firecrawl,
        "search",
        lambda *_: (_ for _ in ()).throw(RuntimeError("secret")),
    )
    with pytest.raises(ValueError, match="Falha ao coletar"):
        collect(source, profiles)


def test_sesc_empty_and_partial(monkeypatch):
    from bs4 import BeautifulSoup

    from cli import sesc_poc as poc

    source = {
        "id": "sesc_rs",
        "listing_url": poc.LISTING,
        "allowed_domains": ["www.trabalhenosistema.com.br"],
    }
    profiles = [{"enabled": True, "source_ids": [], "keywords": ["dentista"]}]
    html = '<a href="/vaga/vagas-disponiveis/1/2/3/4"><h3>Dentista</h3><h3>Porto Alegre</h3><h3>SESC Centro</h3></a>'
    monkeypatch.setattr(poc, "_page", lambda *_: BeautifulSoup(html, "html.parser"))
    assert (
        normalize(
            collect(
                source, [{"enabled": True, "source_ids": [], "keywords": ["medico"]}]
            ),
            [source],
        )
        == []
    )
    with pytest.raises(ValueError, match="Falha ao coletar"):
        collect(source, profiles)


@pytest.mark.parametrize("portal", ["gupy", "sesc_rs"])
def test_portal_to_database(monkeypatch, tmp_path, portal):
    import time

    from cli import firecrawl_poc, sesc_poc
    from domain.dashboard import list_jobs
    from domain.ingest import ingest
    from storage import connect

    profile = {
        "id": "odonto",
        "enabled": True,
        "source_ids": [],
        "keywords": ["dentista"],
        "preferred_cities": ["Porto Alegre"],
    }
    roles = ["Dentista", "Dentista Pediatra", "Enfermeiro"]
    if portal == "gupy":
        source = {
            "id": portal,
            "name": "Gupy",
            "listing_url": firecrawl_poc.BOARD,
            "allowed_domains": ["oralsin.gupy.io"],
        }
        urls = [firecrawl_poc.BOARD + f"jobs/{i}" for i in range(1, 4)]
        monkeypatch.setattr(firecrawl_poc.firecrawl, "map_site", lambda _: urls)
        monkeypatch.setattr(firecrawl_poc.firecrawl, "search", lambda *_: urls)

        def scrape(url, **kwargs):
            role = roles[urls.index(url)]
            return {
                "metadata": {
                    "url": url,
                    "jsonLd": {
                        "@type": "JobPosting",
                        "title": role,
                        "hiringOrganization": {"name": "Clínica"},
                        "jobLocation": {
                            "address": {
                                "addressRegion": "RS",
                                "addressLocality": "Porto Alegre",
                            }
                        },
                    },
                },
                "markdown": "",
            }

        monkeypatch.setattr(firecrawl_poc.firecrawl, "scrape", scrape)
    else:
        source = {
            "id": portal,
            "name": "Sesc",
            "listing_url": sesc_poc.LISTING,
            "allowed_domains": ["www.trabalhenosistema.com.br"],
            "wait_for_ms": 123,
        }
        urls = [
            f"https://www.trabalhenosistema.com.br/vaga/vagas-disponiveis/1/2/3/{i}"
            for i in range(1, 4)
        ]

        def scrape(url, **kwargs):
            assert kwargs["wait_for_ms"] == 123
            if url == source["listing_url"]:
                html = "".join(
                    f'<a href="{u}"><h3>{r}</h3><h3>Porto Alegre</h3><h3>SESC Centro</h3></a>'
                    for u, r in zip(urls, roles)
                )
            else:
                i = urls.index(url)
                html = f"<h2>Cargo</h2><h3>{roles[i]}</h3><h2>Cidade</h2><h3>Porto Alegre</h3><h2>SESC Centro</h2><h3>Porto Alegre</h3><h2>Código</h2><h3>{i + 1}</h3>"
            return {"metadata": {"url": url}, "html": html}

        monkeypatch.setattr(
            sesc_poc,
            "safe_scrape",
            lambda url, *a, **kw: scrape(url, wait_for_ms=kw.get("wait_for_ms", 0)),
        )
    items = normalize(collect(source, [profile]), [source])
    assert {item["role"] for item in items} == set(roles[:2])
    db = connect(tmp_path / "jobs.sqlite")
    assert ingest(db, items, [profile])["inserted"] == 2
    assert ingest(db, items, [profile])["unchanged"] == 2
    assert {item["role"] for item in list_jobs(db, [source], time.time())} == set(
        roles[:2]
    )


def test_gupy_search_limit(monkeypatch):
    from cli import firecrawl_poc as poc

    source = {
        "id": "gupy",
        "listing_url": poc.BOARD,
        "allowed_domains": ["oralsin.gupy.io"],
    }
    profiles = [
        {
            "enabled": True,
            "source_ids": [],
            "keywords": [f"cargo{i}" for i in range(10)],
            "preferred_cities": [f"cidade{i}" for i in range(10)],
        }
    ]
    calls = []
    monkeypatch.setattr(poc.firecrawl, "map_site", lambda _: [])
    monkeypatch.setattr(
        poc.firecrawl, "search", lambda query, _: calls.append(query) or []
    )
    collect(source, profiles)
    assert len(calls) == 20
