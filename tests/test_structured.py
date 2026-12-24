import socket
from types import SimpleNamespace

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
        "accepted_modalities": [],
        "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
        "review_threshold": 40,
        "keep_threshold": 60,
        "notify_threshold": 85,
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


BOARD = "https://oralsin.gupy.io/"
GUPY = {
    "id": "gupy",
    "name": "Gupy",
    "listing_url": BOARD,
    "allowed_domains": ["oralsin.gupy.io"],
}
DENTIST = {
    "id": "odonto",
    "enabled": True,
    "source_ids": [],
    "keywords": ["dentista"],
    "priority_keywords": [],
    "excluded_terms": [],
    "preferred_cities": ["Porto Alegre"],
    "accepted_modalities": [],
    "weights": {"priority_role": 50, "role": 35, "city": 30, "modality": 20},
    "review_threshold": 40,
    "keep_threshold": 60,
    "notify_threshold": 85,
}


def ad(url, title="Dentista"):
    return {
        "metadata": {
            "url": url,
            "jsonLd": {
                "@type": "JobPosting",
                "title": title,
                "hiringOrganization": {"name": "Clínica"},
                "jobLocation": {
                    "address": {
                        "addressRegion": "RS",
                        "addressLocality": "Porto Alegre",
                    }
                },
                "validThrough": "2099-01-18",
            },
        },
        "markdown": "Inscrições abertas até 12 de fevereiro de 2099",
    }


@pytest.fixture
def portal(monkeypatch):
    """Offline Gupy: `pages` overrides the default ad of each URL."""
    from cli import firecrawl_poc as poc

    fake = SimpleNamespace(links={}, results=[], pages={}, calls=[], queries=[])

    def map_site(url):
        links = fake.links.get(url, [])
        if isinstance(links, Exception):
            raise links
        return links

    def scrape(url, **_):
        fake.calls.append(url)
        page = fake.pages.get(url, ad(url))
        if isinstance(page, Exception):
            raise page
        return page

    def search(query, _):
        fake.queries.append(query)
        return fake.results

    monkeypatch.setattr(poc.firecrawl, "map_site", map_site)
    monkeypatch.setattr(poc.firecrawl, "scrape", scrape)
    monkeypatch.setattr(poc.firecrawl, "search", search)
    return fake


def urls(*numbers, board=BOARD):
    return [f"{board}jobs/{n}" for n in numbers]


def test_gupy_isolates_failed_items(portal):
    good, broken, down, gone, removed = urls(1, 2, 3, 4, 5)
    portal.links[BOARD] = [good, broken, down, gone, removed]
    portal.pages = {
        broken: {"metadata": {"url": broken}, "markdown": "private"},
        down: RuntimeError("private"),
        gone: RuntimeError("Página HTTP 404"),
        removed: RuntimeError("Página HTTP 410"),
    }
    report = collect(GUPY, [DENTIST])
    assert [job["source_url"] for job in report["jobs"]] == [good]
    assert {e["source_url"] for e in report["errors"]} == {broken, down}
    assert "private" not in str(report["errors"])
    assert set(report["rejected"]) == {gone, removed}

    portal.links[BOARD] = [broken, down]
    with pytest.raises(ValueError, match="Falha ao coletar"):
        collect(GUPY, [DENTIST])
    portal.links[BOARD] = RuntimeError("private")
    portal.results = [good]
    with pytest.raises(ValueError, match="Falha ao coletar"):
        collect(GUPY, [DENTIST])


def test_gupy_coverage_prioritizes_known_jobs(portal):
    portal.links[BOARD] = urls(*range(100, 160))
    portal.results = urls(110)
    known = [*urls(1), "https://evil.gupy.io/jobs/1", *urls(2)]
    report = collect(GUPY, [DENTIST], known)
    assert len(portal.calls) == report["attempted"] == 30
    assert portal.calls[:4] == [*urls(1, 2, 110), *urls(159)]
    assert portal.queries == ['dentista "Porto Alegre" vaga site:oralsin.gupy.io/jobs']


def test_gupy_several_boards(portal):
    other = "https://outra.gupy.io/"
    source = {
        **GUPY,
        "boards": [BOARD, other],
        "allowed_domains": ["oralsin.gupy.io", "outra.gupy.io"],
    }
    portal.links = {BOARD: urls(1), other: urls(2, board=other)}
    report = collect(source, [DENTIST])
    assert len(normalize(report, [source])) == 2 and report["errors"] == []
    assert [q.rsplit(" ", 1)[1] for q in portal.queries] == [
        "site:oralsin.gupy.io/jobs",
        "site:outra.gupy.io/jobs",
    ]
    portal.links[other] = RuntimeError("private")
    report = collect(source, [DENTIST])
    assert len(report["jobs"]) == 1
    assert report["errors"] == [{"board": other, "error": "Falha ao mapear o portal"}]


def test_collected_job_alerts_exactly_once_end_to_end(portal, tmp_path, monkeypatch):
    import time
    from datetime import datetime, timedelta

    import integrations
    from domain.ingest import ingest, open_urls
    from integrations.delivery import dispatch
    from storage import claim, connect

    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.org/webhook")
    sent = []
    monkeypatch.setattr(
        integrations, "notify", lambda job: sent.append(job["deadline"]) or "id"
    )
    db = connect(tmp_path / "jobs.sqlite")
    portal.links[BOARD] = urls(1)
    start = datetime.fromisoformat("2026-12-20T12:00:00-03:00")

    def cycle(number):
        report = collect(GUPY, [DENTIST], open_urls(db, "gupy", time.time()))
        report["collected_at"] = (start + timedelta(hours=number)).isoformat()
        counts = ingest(
            db,
            normalize(report, [GUPY]),
            [DENTIST],
            origin="firecrawl",
            rejected_urls=report["rejected"],
            collected_at=report["collected_at"],
        )
        now = start.timestamp() + 3600 * number + 1
        while task := claim(db, "worker", now):
            dispatch(db, task, lambda: now, [DENTIST], GUPY)
        return counts

    assert cycle(0)["inserted"] == 1
    assert cycle(1)["unchanged"] == 1
    assert sent == ["2099-02-12"]

    # The known job left the map and its page is gone, so it needs a check.
    portal.links[BOARD] = []
    portal.pages = {urls(1)[0]: RuntimeError("Página HTTP 404")}
    assert cycle(2)["updated"] == 1
    reason = "SELECT reason FROM reviews WHERE action IS NULL"
    assert db.execute(reason).fetchall()[0][0] == "vaga ausente da listagem"
    # It returns under the same address and must not be announced again.
    portal.pages = {}
    assert cycle(3)["updated"] == 1
    assert db.execute(reason).fetchall() == []
    assert len(sent) == 1
