"""Only external collection engine used by the scheduler, CLI and local samples."""

import json
import os
from urllib.parse import urlsplit

import urllib3

MAX_RESPONSE = 16 * 1024 * 1024  # Includes base64 overhead for a 10 MB document.
_http = urllib3.PoolManager(timeout=urllib3.Timeout(connect=5, read=65), retries=False)


def _post(endpoint: str, payload: dict) -> dict:
    base = os.getenv("FIRECRAWL_URL", "http://127.0.0.1:13002").rstrip("/")
    parts = urlsplit(base)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.path
        or parts.query
        or parts.fragment
    ):
        raise ValueError("FIRECRAWL_URL deve indicar a origem da API sem /v2")
    try:
        response = _http.request(
            "POST",
            f"{base}/v2/{endpoint}",
            json=payload,
            redirect=False,
            preload_content=False,
        )
        try:
            if not 200 <= response.status < 300:
                raise RuntimeError(f"Firecrawl HTTP {response.status}")
            body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise ValueError("Resposta Firecrawl excede o limite")
        finally:
            response.close()
            response.release_conn()
    except (urllib3.exceptions.HTTPError, OSError):
        raise RuntimeError("Firecrawl indisponível") from None
    try:
        result = json.loads(body)
    except ValueError:
        raise ValueError("JSON inválido do Firecrawl") from None
    if not isinstance(result, dict) or result.get("success") is not True:
        raise ValueError("Resposta Firecrawl inválida ou incompleta")
    if endpoint == "map":
        return result
    if not isinstance(result.get("data"), dict):
        raise TypeError("Campo data inválido")
    return result["data"]


def scrape(
    url: str,
    *,
    render_html: bool = False,
    wait_for_ms: int = 0,
    preserve_pdf: bool = False,
) -> dict:
    fmt = "html" if render_html else "markdown"
    payload = {"url": url, "formats": [fmt], "onlyMainContent": not render_html}
    if wait_for_ms:
        payload["waitFor"] = wait_for_ms
    if preserve_pdf:
        # Keep the original PDF for page-level evidence and local OCR.
        payload["parsers"] = []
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
