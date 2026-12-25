import json
import socket

import pytest

from cli import firecrawl_poc as poc


@pytest.fixture(autouse=True)
def public_network(monkeypatch):
    from discovery import _last_request

    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 443))]
    )
    monkeypatch.setattr("discovery.time.sleep", lambda _: None)
    monkeypatch.setattr("discovery.time.monotonic", lambda: 100)
    _last_request.clear()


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

    def scrape(url, **kwargs):
        calls.append(url)
        if url == sample[1]:
            raise RuntimeError("Página HTTP 404")
        return {
            "metadata": {
                "url": url,
                "jsonLd": {
                    "@type": "JobPosting",
                    "title": "Dentista" if url == first else "Auxiliar",
                    "jobLocation": {
                        "address": {"addressRegion": "RS", "addressLocality": "Canoas"}
                    },
                },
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
    assert report["attempted"] == 6 and len(report["rejected"]) == 5
    assert sample[1] in report["rejected"]
    assert not report["errors"] and len(report["jobs"]) == 1
    assert report["jobs"][0]["origin"] == "search"
    assert report["jobs"][0]["deadline"] == "2027-03-20"

    monkeypatch.setattr(
        poc.firecrawl,
        "scrape",
        lambda url, **kwargs: {"metadata": {"url": url}, "markdown": "Sem dados"},
    )
    assert poc.main() == 1
    assert json.loads(output.read_text()) == report
