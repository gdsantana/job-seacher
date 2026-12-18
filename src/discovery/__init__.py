"""Public HTML discovery with a connection pinned to a validated address."""

import ipaddress
import socket
import threading
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

import urllib3
from bs4 import BeautifulSoup


class DiscoveryError(Exception):
    pass


class LayoutError(DiscoveryError):
    pass


_locks = {}
_locks_guard = threading.Lock()
_last_request = {}


def _target(url, allowed):
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        raise DiscoveryError("URL inválida")
    host = parts.hostname.lower().rstrip(".")
    if host not in {d.lower().rstrip(".") for d in allowed}:
        raise DiscoveryError("Domínio não permitido")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        addresses = {
            item[4][0]
            for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        }
        if not addresses or any(
            not ipaddress.ip_address(ip).is_global for ip in addresses
        ):
            raise DiscoveryError("Destino não público")
    except (OSError, ValueError) as exc:
        raise DiscoveryError("Falha ao resolver destino") from exc
    return parts, host, port, min(addresses)


class PublicHTTPClient:
    def __init__(
        self,
        allowed_domains,
        *,
        timeout=15,
        max_bytes=10_000_000,
        max_redirects=5,
        interval=1,
    ):
        self.allowed_domains = allowed_domains
        self.timeout, self.max_bytes, self.max_redirects, self.interval = (
            timeout,
            max_bytes,
            max_redirects,
            interval,
        )

    def get(self, url, etag=None, last_modified=None):
        headers = {"User-Agent": "job-searcher/1.0", "Accept-Encoding": "identity"}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        for redirects in range(self.max_redirects + 1):
            parts, host, port, address = _target(url, self.allowed_domains)
            authority = f"[{host}]" if ":" in host else host
            if port != (443 if parts.scheme == "https" else 80):
                authority += f":{port}"
            headers["Host"] = authority
            with _locks_guard:
                lock = _locks.setdefault(host, threading.Lock())
            with lock:
                delay = self.interval - (time.monotonic() - _last_request.get(host, 0))
                if delay > 0:
                    time.sleep(delay)
                pool_cls = (
                    urllib3.HTTPSConnectionPool
                    if parts.scheme == "https"
                    else urllib3.HTTPConnectionPool
                )
                kwargs = {
                    "timeout": urllib3.Timeout(total=self.timeout),
                    "retries": False,
                }
                if parts.scheme == "https":
                    kwargs.update(
                        assert_hostname=host,
                        server_hostname=host,
                        cert_reqs="CERT_REQUIRED",
                    )
                pool = pool_cls(address, port, **kwargs)
                try:
                    path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
                    response = pool.request(
                        "GET",
                        path,
                        headers=headers,
                        redirect=False,
                        preload_content=False,
                    )
                    _last_request[host] = time.monotonic()
                    try:
                        if response.status in (301, 302, 303, 307, 308):
                            location = response.headers.get("Location")
                            if not location or redirects == self.max_redirects:
                                raise DiscoveryError(
                                    "Redirecionamento inválido ou limite excedido"
                                )
                            url = urljoin(url, location)
                            # Validators belong to the original resource, not another URL.
                            headers.pop("If-None-Match", None)
                            headers.pop("If-Modified-Since", None)
                            continue
                        if response.status != 304 and not 200 <= response.status < 300:
                            raise DiscoveryError(f"HTTP {response.status}")
                        content = (
                            response.read(self.max_bytes + 1)
                            if response.status != 304
                            else b""
                        )
                        if len(content) > self.max_bytes:
                            raise DiscoveryError("Conteúdo excede o limite")
                        return {
                            "url": url,
                            "content": content,
                            "content_type": response.headers.get("Content-Type", ""),
                            "etag": response.headers.get("ETag"),
                            "last_modified": response.headers.get("Last-Modified"),
                            "unchanged": response.status == 304,
                        }
                    finally:
                        response.close()
                finally:
                    pool.close()
        raise DiscoveryError("Limite de redirecionamentos excedido")


class HTMLAdapter:
    def __init__(self, source):
        self.source = source
        self.client = PublicHTTPClient(source["allowed_domains"])

    def fetch(self, reference):
        return self.client.get(
            reference["url"], reference.get("etag"), reference.get("last_modified")
        )

    def discover(self, source, checkpoint):
        checkpoint = checkpoint or {}
        url = source["listing_url"]
        visited, references = set(), {}
        max_pages = source.get("max_pages", 10)
        for page in range(max_pages):
            if url in visited:
                raise DiscoveryError("Ciclo de paginação")
            visited.add(url)
            result = self.client.get(
                url,
                checkpoint.get("etag")
                if page == 0 and not source.get("next_selector")
                else None,
                checkpoint.get("last_modified")
                if page == 0 and not source.get("next_selector")
                else None,
            )
            if result["unchanged"]:
                return {"references": [], "checkpoint": checkpoint, "unchanged": True}
            if page == 0:
                next_checkpoint = {
                    "etag": result["etag"],
                    "last_modified": result["last_modified"],
                }
            soup = BeautifulSoup(result["content"], "html.parser")
            links = soup.select(source["link_selector"])
            if not links and not (
                source.get("empty_selector")
                and soup.select_one(source["empty_selector"])
            ):
                raise LayoutError("Listagem não reconhecida")
            for link in links:
                if not link.get("href"):
                    continue
                target = urljoin(result["url"], link["href"])
                if target not in references:
                    references[target] = {
                        "url": target,
                        "title": link.get_text(" ", strip=True),
                        "origin_url": result["url"],
                        "attachments": [],
                    }
                if source.get("attachment_selector"):
                    for attachment in link.parent.select(source["attachment_selector"]):
                        if attachment.get("href"):
                            attachment_url = urljoin(result["url"], attachment["href"])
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
                    "checkpoint": next_checkpoint,
                    "unchanged": False,
                }
            url = urljoin(result["url"], next_link["href"])
        raise DiscoveryError("Limite de páginas excedido")


ADAPTERS = {"html": HTMLAdapter}
