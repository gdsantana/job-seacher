import json
from types import SimpleNamespace

import pytest

from integrations import firecrawl


def test_local_api_contract(monkeypatch):
    url = "https://oralsin.gupy.io/jobs/123"
    page = {"markdown": "Texto", "metadata": {"statusCode": 200}}

    def request(method, endpoint, **kwargs):
        assert method == "POST" and kwargs["redirect"] is False
        if endpoint == "http://127.0.0.1:13002/v2/map":
            assert kwargs["json"] == {
                "url": "https://oralsin.gupy.io/",
                "limit": 150,
                "sitemap": "include",
            }
            return SimpleNamespace(
                status=200, data=json.dumps({"success": True, "links": [{"url": url}]})
            )
        if endpoint == "http://127.0.0.1:13002/v2/search":
            assert kwargs["json"] == {
                "query": "dentista",
                "limit": 1,
                "sources": [{"type": "web"}],
            }
            data = {"web": [{"url": url}, {"url": "ignored"}]}
        else:
            assert endpoint == "http://127.0.0.1:13002/v2/scrape"
            assert kwargs["json"] == {
                "url": url,
                "formats": ["markdown"],
                "onlyMainContent": True,
            }
            data = page
        return SimpleNamespace(
            status=200, data=json.dumps({"success": True, "data": data})
        )

    monkeypatch.setattr(firecrawl._http, "request", request)
    assert firecrawl.map_site("https://oralsin.gupy.io/") == [url]
    assert firecrawl.search("dentista", 1) == [url]
    assert firecrawl.scrape(url) == page


def test_empty_search_and_page_error(monkeypatch):
    monkeypatch.setattr(firecrawl, "_post", lambda *_: {})
    assert firecrawl.search("dentista", 5) == []
    monkeypatch.setattr(
        firecrawl,
        "_post",
        lambda *_: {"metadata": {"statusCode": 403}, "markdown": "blocked"},
    )
    with pytest.raises(RuntimeError, match="403"):
        firecrawl.scrape("https://oralsin.gupy.io/jobs/123")


@pytest.mark.parametrize(
    "status,body", [(503, b"error"), (200, b"not-json"), (200, b'{"success":false}')]
)
def test_api_errors(monkeypatch, status, body):
    monkeypatch.setattr(
        firecrawl._http,
        "request",
        lambda *a, **kw: SimpleNamespace(status=status, data=body),
    )
    with pytest.raises((RuntimeError, ValueError)):
        firecrawl.search("dentista", 5)
