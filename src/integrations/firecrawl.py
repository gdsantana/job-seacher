"""Read-only Firecrawl v2 client for the local proof of concept."""

import json

import urllib3

BASE_URL = "http://127.0.0.1:13002/v2"
_http = urllib3.PoolManager(timeout=urllib3.Timeout(connect=5, read=65), retries=False)


def _post(endpoint: str, payload: dict) -> dict:
    try:
        response = _http.request(
            "POST", f"{BASE_URL}/{endpoint}", json=payload, redirect=False
        )
    except (urllib3.exceptions.HTTPError, OSError):
        raise RuntimeError("Firecrawl local indisponível") from None
    if not 200 <= response.status < 300:
        raise RuntimeError(f"Firecrawl HTTP {response.status}")
    try:
        result = json.loads(response.data)
    except ValueError:
        raise ValueError("JSON inválido do Firecrawl") from None
    if not isinstance(result, dict) or result.get("success") is not True:
        raise ValueError("Resposta Firecrawl inválida ou incompleta")
    if endpoint == "map":
        return result
    if not isinstance(result.get("data"), dict):
        raise TypeError("Campo data inválido")
    return result["data"]


def scrape(url: str, *, render_html: bool = False) -> dict:
    fmt = "html" if render_html else "markdown"
    payload = {"url": url, "formats": [fmt], "onlyMainContent": not render_html}
    if render_html:
        payload["waitFor"] = 5000
    data = _post("scrape", payload)
    meta = data.get("metadata")
    if not isinstance(meta, dict) or type(meta.get("statusCode")) is not int:
        raise ValueError("Resposta sem status da página")
    if meta["statusCode"] != 200:
        raise RuntimeError(f"Página HTTP {meta['statusCode']}")
    if not isinstance(data.get(fmt), str) or not data[fmt].strip():
        raise ValueError(f"Página sem {fmt}")
    return data


def search(query: str, limit: int) -> list[str]:
    data = _post(
        "search", {"query": query, "limit": limit, "sources": [{"type": "web"}]}
    )
    # The local search engine can return success with an empty data object.
    web = data.get("web") if data else []
    return _urls(web, limit)


def map_site(url: str) -> list[str]:
    result = _post("map", {"url": url, "limit": 150, "sitemap": "include"})
    return _urls(result.get("links"), 150)


def _urls(items, limit):
    if not isinstance(items, list):
        raise TypeError("Resposta sem lista de URLs")
    return [
        item["url"]
        for item in items[:limit]
        if isinstance(item, dict) and isinstance(item.get("url"), str)
    ]
