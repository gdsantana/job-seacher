"""Discover approved links and collect their contents exclusively via Firecrawl."""

import base64
import ipaddress
import socket
import threading
import time
from contextlib import contextmanager
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

from integrations import firecrawl


class DiscoveryError(Exception):
    pass


class LayoutError(DiscoveryError):
    pass


# Called after each request, so that long collections can report progress.
progress = lambda: None

_locks = {}
_locks_guard = threading.Lock()
_last_request = {}


@contextmanager
def _host_slot(host):
    with _locks_guard:
        lock = _locks.setdefault(host, threading.Lock())
    with lock:
        delay = _last_request.get(host, 0) + 1 - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        try:
            yield
        finally:
            _last_request[host] = time.monotonic()
            progress()


def _host(url, allowed):
    if not isinstance(url, str) or "\\" in url or any(c.isspace() for c in url):
        raise DiscoveryError("URL inválida")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
        _ = parts.port
    except ValueError:
        raise DiscoveryError("URL inválida") from None
    if parts.scheme not in ("http", "https") or not host or parts.username is not None:
        raise DiscoveryError("URL inválida")
    domains = {d.lower().rstrip(".") for d in allowed}
    if host not in domains:
        raise DiscoveryError("Domínio não permitido")
    return host


def _target(url, allowed):
    host = _host(url, allowed)
    try:
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        }
        if not addresses or any(
            not ipaddress.ip_address(ip).is_global for ip in addresses
        ):
            raise DiscoveryError("Destino não público")
    except (OSError, ValueError) as exc:
        raise DiscoveryError("Falha ao resolver destino") from exc
    return host


def safe_scrape(url, allowed, *, listing=False, wait_for_ms=0):
    """Scrape an allowlisted public target and validate Firecrawl's final URL."""
    host = _target(url, allowed)
    with _host_slot(host):
        try:
            data = firecrawl.scrape(
                url,
                render_html=listing,
                wait_for_ms=wait_for_ms,
                preserve_pdf=not listing,
            )
        except (RuntimeError, TypeError, ValueError) as exc:
            raise DiscoveryError(f"Falha ao coletar via Firecrawl: {exc}") from exc
    final = data.get("metadata", {}).get("url")
    _target(final, allowed)
    return data


def safe_map_site(url, allowed):
    host = _target(url, allowed)
    with _host_slot(host):
        links = firecrawl.map_site(url)
    result = []
    for link in links:
        try:
            _host(link, allowed)
        except DiscoveryError:
            continue
        result.append(link)
    return result


class FirecrawlAdapter:
    def __init__(self, source):
        self.allowed = source["allowed_domains"]
        self.wait = source.get("wait_for_ms", 0)

    def _link(self, base, href):
        url = urldefrag(urljoin(base, href)).url
        _host(url, self.allowed)
        return url

    def _scrape(self, url, *, listing):
        return safe_scrape(url, self.allowed, listing=listing, wait_for_ms=self.wait)

    def fetch(self, reference):
        data = self._scrape(reference["url"], listing=False)
        kind = (
            str(data["metadata"].get("contentType", "")).split(";")[0].lower().strip()
        )
        text = data["markdown"]
        if kind == "application/pdf":
            try:
                content = base64.b64decode(text, validate=True)
            except ValueError:
                raise DiscoveryError("PDF inválido do Firecrawl") from None
            if b"%PDF-" not in content[:1024]:
                raise DiscoveryError("Resposta não contém um PDF")
        elif kind in ("text/html", "application/xhtml+xml", "text/plain"):
            if urlsplit(reference["url"]).path.lower().endswith(".pdf"):
                raise DiscoveryError(
                    "O endereço do edital devolveu uma página em vez do PDF"
                )
            content, kind = text.encode(), "text/markdown"
        else:
            raise DiscoveryError("Tipo de documento não suportado pelo Firecrawl")
        if len(content) > 10_000_000:
            raise DiscoveryError("Conteúdo excede o limite")
        return {"content": content, "content_type": kind}

    def discover(self, source, checkpoint):
        url = source["listing_url"]
        visited, references = set(), {}
        for _ in range(source.get("max_pages", 10)):
            if url in visited:
                raise DiscoveryError("Ciclo de paginação")
            visited.add(url)
            data = self._scrape(url, listing=True)
            origin = data["metadata"]["url"]
            soup = BeautifulSoup(data["html"], "html.parser")
            links = soup.select(source["link_selector"])
            if not links and not (
                source.get("empty_selector")
                and soup.select_one(source["empty_selector"])
            ):
                raise LayoutError("Listagem não reconhecida")
            for link in links:
                if not link.get("href"):
                    continue
                target = self._link(origin, link["href"])
                if target not in references:
                    references[target] = {
                        "url": target,
                        "title": link.get_text(" ", strip=True),
                        "origin_url": origin,
                        "attachments": [],
                    }
                if source.get("attachment_selector"):
                    for attachment in link.parent.select(source["attachment_selector"]):
                        if attachment.get("href"):
                            attachment_url = self._link(origin, attachment["href"])
                            if attachment_url not in references[target]["attachments"]:
                                references[target]["attachments"].append(attachment_url)
            next_link = (
                soup.select_one(source["next_selector"])
                if source.get("next_selector")
                else None
            )
            if not next_link or not next_link.get("href"):
                return {
                    "references": list(references.values()),
                    "checkpoint": {},
                }
            url = self._link(origin, next_link["href"])
        raise DiscoveryError("Limite de páginas excedido")


ADAPTERS = {"firecrawl": FirecrawlAdapter}
