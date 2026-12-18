"""Run a bounded local sample without starting the Job Searcher pipeline."""

import json
import sys
from datetime import datetime
from pathlib import Path

from discovery import ADAPTERS
from domain.config import load_config
from domain.decision import TZ
from domain.gupy_jobs import job_url, parse_job
from integrations import firecrawl

CITIES = ["Porto Alegre", "Canoas", "Gravataí", "Viamão"]
BOARD = "https://oralsin.gupy.io/"
OUTPUT = Path("data/firecrawl-poa.json")


def collect() -> dict:
    _, profiles = load_config("config", ADAPTERS)
    profile = next(
        (p for p in profiles if p["id"] == "odontologia" and p["enabled"]), None
    )
    if not profile:
        raise ValueError("Perfil odontologia inativo ou ausente")
    searches, errors, jobs, rejected = [], [], [], []
    try:
        mapped = {
            url
            for link in firecrawl.map_site(BOARD)
            if link.startswith(BOARD) and (url := job_url(link))
        }
    except (RuntimeError, TypeError, ValueError) as exc:
        errors.append({"board": BOARD, "error": str(exc)})
        mapped = set()
    # shortcut: sample by numeric ID, use pagination for full coverage.
    sample = sorted(mapped, key=lambda url: int(url.rsplit("/", 1)[1]), reverse=True)[
        :5
    ]
    candidates = dict.fromkeys(sample, "map")
    for city in CITIES:
        query = f'dentista "{city}" vaga site:gupy.io/jobs'
        try:
            results = firecrawl.search(query, 5)
        except (RuntimeError, TypeError, ValueError) as exc:
            errors.append({"query": query, "error": str(exc)})
            continue
        urls = [url for result in results if (url := job_url(result))]
        searches.append(
            {"query": query, "results": len(results), "eligible_urls": urls}
        )
        for url in urls:
            if len(candidates) < 10 or url in candidates:
                candidates[url] = "search"

    for url, origin in candidates.items():
        try:
            data = firecrawl.scrape(url)
            job = parse_job(url, data, CITIES, profile["keywords"])
        except RuntimeError as exc:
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
        "cities": CITIES,
        "map": {"board": BOARD, "eligible": len(mapped), "sample": sample},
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
