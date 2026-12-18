import socket

import pytest

from discovery import (
    DiscoveryError,
    HTMLAdapter,
    LayoutError,
    PublicHTTPClient,
    _target,
)


def result(content, url="https://example.org/list", unchanged=False):
    return {
        "url": url,
        "content": content.encode(),
        "etag": "tag",
        "last_modified": None,
        "content_type": "text/html",
        "unchanged": unchanged,
    }


def test_pagination_deduplication_and_attachments(monkeypatch):
    source = {
        "listing_url": "https://example.org/list",
        "allowed_domains": ["example.org"],
        "link_selector": "article > a.notice",
        "attachment_selector": "a.pdf",
        "next_selector": "a.next",
    }
    adapter = HTMLAdapter(source)
    pages = [
        result(
            '<article><a class="notice" href="/n">Edital</a><a class="pdf" href="/a.pdf">PDF</a></article><a class="next" href="/2">Próxima</a>'
        ),
        result(
            '<article><a class="notice" href="/n">Edital</a><a class="pdf" href="/b.pdf">PDF</a></article>',
            "https://example.org/2",
        ),
    ]
    monkeypatch.setattr(adapter.client, "get", lambda *args: pages.pop(0))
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
    adapter = HTMLAdapter(source)
    monkeypatch.setattr(
        adapter.client, "get", lambda *args: result('<p class="empty">Sem vagas</p>')
    )
    assert adapter.discover(source, {})["references"] == []
    monkeypatch.setattr(adapter.client, "get", lambda *args: result("<p>Alterado</p>"))
    with pytest.raises(LayoutError):
        adapter.discover(source, {"etag": "old"})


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
        socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )

    class Response:
        status = 302

        def __init__(self):
            self.headers = {"Location": "https://evil.org/"}

        def close(self):
            pass

    class Pool:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr("discovery.urllib3.HTTPSConnectionPool", Pool)
    with pytest.raises(DiscoveryError, match="Domínio"):
        PublicHTTPClient(["example.org"], interval=0).get("https://example.org/")
