import json
from io import BytesIO

import pytest
from urllib3 import HTTPResponse

from integrations import firecrawl


def response(status, data):
    return HTTPResponse(
        body=BytesIO(data.encode() if isinstance(data, str) else data),
        status=status,
        preload_content=False,
    )


def test_local_api_contract(monkeypatch):
    monkeypatch.delenv("FIRECRAWL_URL", raising=False)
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
            return response(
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
        return response(status=200, data=json.dumps({"success": True, "data": data}))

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
        lambda *a, **kw: response(status=status, data=body),
    )
    with pytest.raises((RuntimeError, ValueError)):
        firecrawl.search("dentista", 5)


def test_compose_endpoint_and_response_limit(monkeypatch):
    monkeypatch.setenv("FIRECRAWL_URL", "http://api:3002/")
    monkeypatch.setattr(firecrawl, "MAX_RESPONSE", 20)

    def request(method, endpoint, **kwargs):
        assert endpoint == "http://api:3002/v2/scrape"
        assert kwargs["preload_content"] is False
        return response(200, b"x" * 21)

    monkeypatch.setattr(firecrawl._http, "request", request)
    with pytest.raises(ValueError, match="excede"):
        firecrawl.scrape("https://example.org")
    monkeypatch.setenv("FIRECRAWL_URL", "http://api:3002/v2")
    with pytest.raises(ValueError, match="FIRECRAWL_URL"):
        firecrawl.scrape("https://example.org")
