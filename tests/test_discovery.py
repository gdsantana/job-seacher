import socket

import pytest

from discovery import (
    DiscoveryError,
    FirecrawlAdapter,
    LayoutError,
    _target,
    firecrawl,
    safe_map_site,
    safe_scrape,
)


@pytest.fixture(autouse=True)
def public_dns(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr("discovery.time.sleep", lambda _: None)


def result(content, url="https://example.org/list"):
    return {
        "html": content,
        "metadata": {"url": url, "statusCode": 200, "contentType": "text/html"},
    }


def test_pagination_deduplication_and_attachments(monkeypatch):
    source = {
        "listing_url": "https://example.org/list",
        "allowed_domains": ["example.org"],
        "link_selector": "article > a.notice",
        "attachment_selector": "a.pdf",
        "next_selector": "a.next",
    }
    adapter = FirecrawlAdapter(source)
    pages = [
        result(
            '<article><a class="notice" href="/n">Edital</a><a class="pdf" href="/a.pdf">PDF</a></article><a class="next" href="/2">Próxima</a>'
        ),
        result(
            '<article><a class="notice" href="/n">Edital</a><a class="pdf" href="/b.pdf">PDF</a></article>',
            "https://example.org/2",
        ),
    ]
    monkeypatch.setattr(firecrawl, "_post", lambda *args: pages.pop(0))
    batch = adapter.discover(source, {})
    assert len(batch["references"]) == 1
    assert batch["references"][0]["attachments"] == [
        "https://example.org/a.pdf",
        "https://example.org/b.pdf",
    ]


def test_empty_and_layout_error(monkeypatch):
    source = {
        "listing_url": "https://example.org",
        "allowed_domains": ["example.org"],
        "link_selector": "article a",
        "empty_selector": ".empty",
    }
    adapter = FirecrawlAdapter(source)
    monkeypatch.setattr(
        firecrawl, "_post", lambda *args: result('<p class="empty">Sem vagas</p>')
    )
    assert adapter.discover(source, {})["references"] == []
    monkeypatch.setattr(firecrawl, "_post", lambda *args: result("<p>Alterado</p>"))
    with pytest.raises(LayoutError):
        adapter.discover(source, {})


def test_rejects_private_and_mixed_dns(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (0, 0, 0, "", ("8.8.8.8", 443)),
            (0, 0, 0, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(DiscoveryError):
        _target("https://example.org/", ["example.org"])
    with pytest.raises(DiscoveryError):
        _target("https://other.org/", ["example.org"])


def test_redirect_revalidated(monkeypatch):
    monkeypatch.setattr(
        firecrawl, "_post", lambda *_: result("<a></a>", "https://evil.org/")
    )
    src = {
        "listing_url": "https://example.org/list",
        "allowed_domains": ["example.org"],
        "link_selector": "a",
    }
    with pytest.raises(DiscoveryError, match="Domínio"):
        FirecrawlAdapter(src).discover(src, None)


def test_fails_closed_when_firecrawl_is_down(monkeypatch):
    calls = []

    def fail(endpoint, payload):
        calls.append(endpoint)
        raise RuntimeError("Firecrawl indisponível")

    monkeypatch.setattr(firecrawl, "_post", fail)
    source = {
        "listing_url": "https://example.org/jobs",
        "allowed_domains": ["example.org"],
    }
    adapter = FirecrawlAdapter(source)
    with pytest.raises(DiscoveryError):
        adapter.discover(source, None)
    with pytest.raises(DiscoveryError):
        adapter.fetch({"url": "https://example.org/job"})
    with pytest.raises(DiscoveryError):
        adapter.fetch({"url": "https://other.org/job"})
    assert calls == ["scrape", "scrape"]


def test_rendered_listing_and_markdown(monkeypatch):
    from discovery import ADAPTERS
    from domain.config import load_config
    from extraction import extract

    assert set(ADAPTERS) == {"firecrawl"}
    source = next(s for s in load_config("config", ADAPTERS)[0] if s["id"] == "sesc_rs")

    def post(endpoint, payload):
        assert endpoint == "scrape" and payload["waitFor"] == 5000
        if payload["formats"] == ["html"]:
            return result(
                """
            <a href="/vaga/vagas-disponiveis/1/2/3/4"><div><h3>Auxiliar</h3></div><div><h3>SESC Centro</h3></div></a>
            <a href="/vaga/vagas-disponiveis/1/2/3/4#apply"><h3>SESC Centro</h3></a>
            <a href="/vaga/vagas-disponiveis/1/2/3/5"><h3>SENAC</h3></a>
            """,
                payload["url"],
            )
        assert payload["formats"] == ["markdown"] and payload["parsers"] == []
        return {
            "metadata": {
                "url": payload["url"],
                "contentType": "text/html; charset=utf-8",
                "statusCode": 200,
            },
            "markdown": "Vaga de dentista",
        }

    monkeypatch.setattr(firecrawl, "_post", post)
    adapter = FirecrawlAdapter(source)
    (ref,) = adapter.discover(source, None)["references"]
    assert ref["url"].endswith("/1/2/3/4")
    doc = adapter.fetch(ref)
    assert extract(doc["content"], doc["content_type"]) == [
        {"page": 0, "method": "firecrawl", "text": "Vaga de dentista"}
    ]


@pytest.mark.parametrize(
    ("kind", "body"),
    [
        ("application/pdf", "inválido"),
        ("application/pdf", "YQ=="),
        ("text/html", "sem acesso"),
    ],
)
def test_bad_pdf_never_becomes_a_version(monkeypatch, kind, body):
    url = "https://example.org/job.pdf"
    monkeypatch.setattr(
        firecrawl,
        "_post",
        lambda *_: {
            "metadata": {"url": url, "contentType": kind, "statusCode": 200},
            "markdown": body,
        },
    )
    with pytest.raises(DiscoveryError):
        FirecrawlAdapter({"allowed_domains": ["example.org"]}).fetch({"url": url})


def test_safe_scrape_rejects_private_destination_and_invalid_final_url(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("10.0.0.1", 443))]
    )
    monkeypatch.setattr(
        firecrawl, "scrape", lambda *a, **k: pytest.fail("must not scrape")
    )
    with pytest.raises(DiscoveryError, match="Destino não público"):
        safe_scrape("https://example.org/job", ["example.org"])

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr(
        firecrawl, "scrape", lambda *a, **k: {"metadata": {"url": "https://127.0.0.1/"}}
    )
    with pytest.raises(DiscoveryError):
        safe_scrape("https://example.org/job", ["example.org"])


def test_map_and_scrape_share_host_interval(monkeypatch):
    from discovery import _last_request

    _last_request.clear()
    now, sleeps, calls = [10.0], [], []
    monkeypatch.setattr("discovery.time.monotonic", lambda: now[0])
    monkeypatch.setattr(
        "discovery.time.sleep",
        lambda delay: (sleeps.append(delay), now.__setitem__(0, now[0] + delay)),
    )
    monkeypatch.setattr(firecrawl, "map_site", lambda _: calls.append("map") or [])
    monkeypatch.setattr(
        firecrawl,
        "scrape",
        lambda url, **kw: calls.append("scrape") or {"metadata": {"url": url}},
    )
    allowed = ["example.org"]
    safe_map_site("https://example.org/list", allowed)
    safe_scrape("https://example.org/job", allowed)
    assert calls == ["map", "scrape"] and sleeps == [1.0]
