"""Read one Sesc vacancy in Porto Alegre from the public Fecomércio-RS portal."""

import itertools
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from discovery import DiscoveryError, _host, safe_scrape
from domain.decision import PII, TZ
from domain.gupy_jobs import _norm

LISTING = "https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis"
DETAIL = re.compile(
    r"https://www\.trabalhenosistema\.com\.br/vaga/vagas-disponiveis/\d+/\d+/\d+/\d+"
)
OUTPUT = Path("data/sesc-poa.json")


def _page(url, wait_for_ms=5000, allowed=None):
    allowed = allowed or ["www.trabalhenosistema.com.br"]
    page = safe_scrape(url, allowed, listing=True, wait_for_ms=wait_for_ms)
    if page["metadata"].get("url") != url:
        raise ValueError("O portal redirecionou a página solicitada")
    return BeautifulSoup(page["html"], "html.parser")


def _text(node):
    return " ".join(node.get_text(" ").split())


def collect(source=None, profiles=None):
    listing = source["listing_url"] if source else LISTING
    allowed = source["allowed_domains"] if source else ["www.trabalhenosistema.com.br"]
    try:
        _host(listing, allowed)
    except DiscoveryError:
        raise ValueError("Domínio não permitido") from None
    cards = {}
    page = (
        _page(listing, source.get("wait_for_ms", 5000), allowed)
        if source
        else _page(listing)
    )
    for link in page.select("a[href]"):
        url = urljoin(listing, link["href"])
        if DETAIL.fullmatch(url):
            try:
                _host(url, allowed)
            except DiscoveryError:
                continue
            cards[url] = [_text(h) for h in link.select("h3")]
    matches = {
        url: fields
        for url, fields in cards.items()
        if len(fields) == 3
        and fields[1] == "Porto Alegre"
        and re.search(r"\bSESC\b", fields[2], re.IGNORECASE)
    }
    listed_urls = list(matches)
    malformed = [
        u for u, fields in cards.items() if len(fields) != 3 or not all(fields)
    ]
    if len(malformed) == len(cards):
        raise ValueError("Listagem não reconhecida")
    errors = [
        {"source_url": url, "error": "Anúncio não reconhecido na listagem"}
        for url in malformed
    ]
    if profiles is None:
        if not matches:
            raise ValueError("Nenhum anúncio do Sesc de Porto Alegre identificado")
        selected = [
            next(
                (
                    u
                    for u, fields in matches.items()
                    if fields[0] == "AUXILIAR ADMINISTRATIVO I"
                ),
                next(iter(matches)),
            )
        ]
    else:
        keywords = [
            k for p in profiles if p.get("enabled") for k in p.get("keywords", [])
        ]
        selected = [
            u
            for u, fields in matches.items()
            if any(
                re.search(rf"\b{re.escape(_norm(k))}\b", _norm(fields[0]))
                for k in keywords
            )
        ]
    jobs, failed = [], 0
    for url in selected:
        try:
            jobs.append(
                _job(
                    url,
                    matches[url],
                    source.get("wait_for_ms", 5000) if source else None,
                    allowed,
                )
            )
        except (DiscoveryError, TypeError, ValueError, LookupError, AttributeError):
            if profiles is None:
                raise
            failed += 1
            errors.append({"source_url": url, "error": "Falha ao coletar a vaga"})
    report = {
        "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "listing_url": listing,
        "cards": len(cards),
        "listing_complete": not malformed
        and not page.select_one('a[rel="next"], a.next, .pagination a[href]'),
        "listing_failed": False,
        "attempted": len(selected),
        "failed": failed,
        "errors": errors,
        "sesc_porto_alegre": len(matches),
        "jobs": jobs,
    }
    if report["listing_complete"]:
        report["listed_urls"] = listed_urls
    return report


def _published(value):
    """Convert the date, leaving an unusable one for normalize to drop."""
    try:
        return datetime.strptime(value, "%d/%m/%Y").date().isoformat()
    except (TypeError, ValueError):
        return value


def _job(url, card, wait_for_ms=None, allowed=None):
    role, city, unit = card
    page = _page(url, wait_for_ms, allowed) if wait_for_ms is not None else _page(url)
    headings = [(h.name, _text(h)) for h in page.select("h2,h3")]
    fields = {
        label.rstrip(":"): PII.sub("[contato removido]", value)
        for (tag, label), (following, value) in itertools.pairwise(headings)
        if tag == "h2" and following == "h3"
    }
    if (
        fields.get("Cargo") != role
        or fields.get("Cidade") != city
        or fields.get(unit) != city
        or not fields.get("Código", "").isdigit()
    ):
        raise ValueError("Identificação da vaga divergente entre listagem e detalhes")
    return {
        "external_id": fields["Código"],
        "role": role,
        "function": fields.get("Função"),
        "employer": unit,
        "city": city,
        "area": fields.get("Área"),
        "published_on": _published(fields.get("Divulgação")),
        "schedule": fields.get("Horário"),
        "remuneration": fields.get("Remuneração"),
        "pcd_label": ("h2", "Vaga PCD") in headings,
        "activities": fields.get("Atividades"),
        "requirements": fields.get("Requisitos"),
        "selection": fields.get("Etapa"),
        "source_url": url,
    }


def main():
    try:
        report = collect()
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUTPUT.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        tmp.replace(OUTPUT)
    except (DiscoveryError, RuntimeError, TypeError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{report['jobs'][0]['role']} | {report['jobs'][0]['employer']} | {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
