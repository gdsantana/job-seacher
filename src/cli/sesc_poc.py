"""Read one Sesc vacancy in Porto Alegre from the public Fecomércio-RS portal."""

import itertools
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from domain.decision import PII, TZ
from integrations.firecrawl import scrape

LISTING = "https://www.trabalhenosistema.com.br/vagas/vagas-disponiveis"
DETAIL = re.compile(
    r"https://www\.trabalhenosistema\.com\.br/vaga/vagas-disponiveis/\d+/\d+/\d+/\d+"
)
OUTPUT = Path("data/sesc-poa.json")


def _page(url):
    page = scrape(url, render_html=True, wait_for_ms=5000)
    if page["metadata"].get("url") != url:
        raise ValueError("O portal redirecionou a página solicitada")
    return BeautifulSoup(page["html"], "html.parser")


def collect():
    cards = {}
    for link in _page(LISTING).select("a[href]"):
        url = urljoin(LISTING, link["href"])
        if DETAIL.fullmatch(url):
            cards[url] = [h.get_text(" ", strip=True) for h in link.select("h3")]
    matches = {
        url: fields
        for url, fields in cards.items()
        if len(fields) == 3
        and fields[1] == "Porto Alegre"
        and re.search(r"\bSESC\b", fields[2], re.IGNORECASE)
    }
    if not matches:
        raise ValueError(
            f"Nenhum anúncio do Sesc de Porto Alegre identificado em {len(cards)} cartões"
        )
    url = next(
        (
            u
            for u, (role, _, _) in matches.items()
            if role == "AUXILIAR ADMINISTRATIVO I"
        ),
        next(iter(matches)),
    )
    role, city, unit = matches[url]
    headings = [
        (h.name, h.get_text(" ", strip=True)) for h in _page(url).select("h2,h3")
    ]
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
        "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "listing_url": LISTING,
        "cards": len(cards),
        "sesc_porto_alegre": len(matches),
        "jobs": [
            {
                "external_id": fields["Código"],
                "role": role,
                "function": fields.get("Função"),
                "employer": unit,
                "city": city,
                "area": fields.get("Área"),
                "published_on": datetime.strptime(fields["Divulgação"], "%d/%m/%Y")
                .date()
                .isoformat()
                if fields.get("Divulgação")
                else None,
                "schedule": fields.get("Horário"),
                "remuneration": fields.get("Remuneração"),
                "pcd_label": ("h2", "Vaga PCD") in headings,
                "activities": fields.get("Atividades"),
                "requirements": fields.get("Requisitos"),
                "selection": fields.get("Etapa"),
                "source_url": url,
            }
        ],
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
    except (RuntimeError, TypeError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{report['jobs'][0]['role']} | {report['jobs'][0]['employer']} | {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
