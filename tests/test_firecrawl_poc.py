import json

from cli import firecrawl_poc as poc


def test_collect_local_json(monkeypatch, tmp_path):
    output = tmp_path / "jobs.json"
    monkeypatch.setattr(poc, "OUTPUT", output)
    sample = [poc.BOARD + f"jobs/{i}" for i in range(7, 2, -1)]
    first = sample[0]
    calls = []

    def search(query, limit):
        return [
            first + "?source=test",
            "https://localhost/jobs/1",
            first,
            "https://other.gupy.io/jobs/2",
        ]

    def scrape(url):
        calls.append(url)
        if url == sample[1]:
            raise RuntimeError("Página HTTP 404")
        return {
            "metadata": {
                "jsonLd": {
                    "@type": "JobPosting",
                    "title": "Dentista" if url == first else "Auxiliar",
                    "jobLocation": {
                        "address": {"addressRegion": "RS", "addressLocality": "Canoas"}
                    },
                }
            },
            "markdown": "Inscrições abertas até 20 de março de 2027",
        }

    monkeypatch.setattr(
        poc.firecrawl,
        "map_site",
        lambda _: [
            *reversed(sample),
            first,
            poc.BOARD + "jobs/2",
            "https://foreign.gupy.io/jobs/3",
        ],
    )
    monkeypatch.setattr(poc.firecrawl, "search", search)
    monkeypatch.setattr(poc.firecrawl, "scrape", scrape)
    assert poc.main() == 0
    report = json.loads(output.read_text())
    assert calls == [*sample, "https://other.gupy.io/jobs/2"]
    assert report["map"]["eligible"] == 6
    assert report["attempted"] == 6 and len(report["rejected"]) == 4
    assert len(report["errors"]) == len(report["jobs"]) == 1
    assert report["jobs"][0]["origin"] == "search"
    assert report["jobs"][0]["deadline"] == "2027-03-20"

    monkeypatch.setattr(
        poc.firecrawl, "scrape", lambda _: {"metadata": {}, "markdown": "Sem dados"}
    )
    assert poc.main() == 1
    assert json.loads(output.read_text()) == report
