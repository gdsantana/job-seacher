"""Run a bounded local sample without starting the Job Searcher pipeline."""

import itertools
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from discovery import ADAPTERS, DiscoveryError, _host, safe_map_site, safe_scrape
from domain.config import load_config
from domain.decision import TZ
from domain.gupy_jobs import job_url, parse_job
from integrations import firecrawl

CITIES = ["Porto Alegre", "Canoas", "Gravataí", "Viamão"]
BOARD = "https://oralsin.gupy.io/"
OUTPUT = Path("data/firecrawl-poa.json")


def collect(source=None, profiles=None) -> dict:
    if profiles is None:
        _, profiles = load_config("config", ADAPTERS)
    profile = next(
        (p for p in profiles if p.get("id") == "odontologia" and p.get("enabled")), None
    )
    if not profile and profiles is not None and source is None:
        raise ValueError("Perfil odontologia inativo ou ausente")
    board = source["listing_url"] if source else BOARD
    cities = (
        list(
            dict.fromkeys(
                c
                for p in profiles
                if p.get("enabled")
                for c in p.get("preferred_cities", [])
            )
        )
        or CITIES
    )
    if source is None:
        cities = CITIES
        profiles = [profile]
    keywords = list(
        dict.fromkeys(
            k for p in profiles if p.get("enabled") for k in p.get("keywords", [])
        )
    )
    allowed = source["allowed_domains"] if source else [urlsplit(BOARD).hostname]

    def permitted(url):
        try:
            _host(url, allowed)
            return True
        except DiscoveryError:
            return False

    def eligible(url):
        job = job_url(url)
        if not job:
            return None
        domains = allowed if source else [urlsplit(job).hostname]
        return job if permitted(job) or not source and _host(job, domains) else None

    if not permitted(board):
        raise ValueError("Domínio não permitido")
    searches, errors, jobs, rejected = [], [], [], []
    try:
        mapped = {
            url
            for link in safe_map_site(board, allowed)
            if permitted(link) and link.startswith(board) and (url := job_url(link))
        }
    except (RuntimeError, TypeError, ValueError, DiscoveryError) as exc:
        errors.append({"board": board, "error": str(exc)})
        mapped = set()
    # shortcut: sample by numeric ID, use pagination for full coverage.
    sample = sorted(mapped, key=lambda url: int(url.rsplit("/", 1)[1]), reverse=True)[
        :5
    ]
    candidates = dict.fromkeys(sample, "map")
    # shortcut: search at most 20 combinations, use pagination for broader coverage.
    for keyword, city in itertools.islice(
        ((k, c) for k in (keywords if source else ["dentista"]) for c in cities), 20
    ):
        query = f'{keyword} "{city}" vaga site:gupy.io/jobs'
        try:
            results = firecrawl.search(query, 5)
        except (RuntimeError, TypeError, ValueError) as exc:
            errors.append({"query": query, "error": str(exc)})
            continue
        urls = [url for result in results if (url := eligible(result))]
        searches.append(
            {"query": query, "results": len(results), "eligible_urls": urls}
        )
        for url in urls:
            if len(candidates) < 10 or url in candidates:
                candidates[url] = "search"

    for url, origin in candidates.items():
        try:
            data = safe_scrape(url, allowed if source else [urlsplit(url).hostname])
            job = parse_job(url, data, cities, keywords, dental_only=source is None)
        except (RuntimeError, DiscoveryError) as exc:
            errors.append({"source_url": url, "error": str(exc)})
            continue
        except (TypeError, ValueError):
            errors.append(
                {"source_url": url, "error": "Página inválida ou formato incompatível"}
            )
            continue
        if job:
            jobs.append({"origin": origin, **job})
        else:
            rejected.append(url)
    return {
        "collected_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "cities": cities,
        "map": {"board": board, "eligible": len(mapped), "sample": sample},
        "searches": searches,
        "attempted": len(candidates),
        "rejected": rejected,
        "errors": errors,
        "jobs": jobs,
    }


def main() -> int:
    try:
        report = collect()
        if not report["jobs"]:
            print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
            return 1
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        tmp = OUTPUT.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        tmp.replace(OUTPUT)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(
        f"Vagas {len(report['jobs'])} | Descartes {len(report['rejected'])} | Erros {len(report['errors'])} | {OUTPUT}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
