"""Opt-in test for an empty, network-isolated JobOps container, never the homelab."""

import base64
import json
import os
import secrets
from datetime import datetime
from unittest.mock import patch

import urllib3

from cli.worker import run_once
from discovery import ADAPTERS
from domain.config import load_config
from storage import connect
from tests.fixtures.sample import sample_pdf


def smoke():
    base = "http://127.0.0.1:3001"
    user = "synthetic"
    password = secrets.token_urlsafe(24)
    http = urllib3.PoolManager(timeout=10, retries=False)
    response = http.request(
        "POST", base + "/api/auth/setup", json={"username": user, "password": password}
    )
    if response.status != 201:
        raise RuntimeError("Use uma instância JobOps vazia e descartável.")
    headers = {"Authorization": "Bearer " + response.json()["data"]["token"]}
    os.environ.update(
        JOBOPS_URL=base,
        JOBOPS_USER=user,
        JOBOPS_PASSWORD=password,
        HERMES_URL="simulated",
        HERMES_MODEL="simulated",
        HERMES_KEY="simulated",
        DISCORD_WEBHOOK_URL="simulated",
    )
    _, profiles = load_config("config", ADAPTERS)
    profiles[0]["accepted_modalities"] = ["presencial"]
    source = {
        "id": "example",
        "adapter": "firecrawl",
        "enabled": True,
        "listing_url": "https://example.org/list",
        "allowed_domains": ["example.org"],
        "link_selector": "a",
    }
    pdf = sample_pdf()

    def get(endpoint, payload):
        assert endpoint == "scrape"
        url = payload["url"]
        listing = url.endswith("/list")
        meta = {
            "url": url,
            "statusCode": 200,
            "contentType": "text/html" if listing else "application/pdf",
        }
        if listing:
            return {
                "metadata": meta,
                "html": '<a class="notice" href="/edital.pdf">Edital</a>',
            }
        assert url == "https://example.org/edital.pdf" and payload["parsers"] == []
        return {"metadata": meta, "markdown": base64.b64encode(pdf).decode()}

    def classify(pages, keywords):
        assert [p["page"] for p in pages] == [1, 4, 9]
        assert "A1" in pages[1]["text"] and "20h" in pages[1]["text"]
        return [
            {
                "notice_id": "42/2026",
                "employer": "Prefeitura Exemplo",
                "publication_type": "abertura",
                "role": "Cirurgião-dentista",
                "specialty": "Odontopediatria",
                "role_code": "A1",
                "city": "Porto Alegre",
                "state": "RS",
                "modality": "presencial",
                "deadline": "2027-01-15",
                "salary_brl": None,
                "weekly_hours": 20,
                "evidence": pages,
            }
        ]

    now = datetime.fromisoformat("2026-12-18T10:00:00-03:00").timestamp()
    with (
        patch("discovery._target"),
        patch("integrations.firecrawl._post", side_effect=get),
        patch("integrations.classify", side_effect=classify) as model,
        patch("integrations.notify", return_value="simulated") as notify,
    ):
        for _ in range(2):
            db = connect("/app/data/smoke.sqlite")
            assert run_once(db, [source], profiles, lambda: now) == 0
            deliveries = dict(
                db.execute(
                    "SELECT channel,remote_reference FROM deliveries WHERE state='confirmed'"
                )
            )
            assert (
                db.execute("SELECT count(*) FROM pages WHERE method='ocr'").fetchone()[
                    0
                ]
                == 1
            )
            assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1
            assert len(deliveries) == 2
            db.close()
        assert model.call_count == notify.call_count == 1
        data = http.request(
            "GET", base + "/api/jobs/" + deliveries["jobops"], headers=headers
        ).json()["data"]
        assert data["status"] == "discovered" and data["source"] == "manual"
        assert (
            data["deadline"] == "2027-01-15"
            and data["jobUrl"] == "https://example.org/edital.pdf"
        )
        assert data["suitabilityScore"] is None
        assert (
            "Página 4" in data["jobDescription"]
            and "Página 9" in data["jobDescription"]
        )
        assert not data.get("pdfPath") and not data.get("tailoredSummary")
        url = base + "/api/jobs/" + deliveries["jobops"]
        edited = http.request(
            "PATCH", url, headers=headers, json={"deadline": "2027-01-16"}
        )
        assert edited.status == 200
        assert (
            http.request("GET", url, headers=headers).json()["data"]["deadline"]
            == "2027-01-16"
        )
        print(
            json.dumps(
                {
                    "cycles": 2,
                    "status": data["status"],
                    "source": data["source"],
                    "classifications": model.call_count,
                    "alerts": notify.call_count,
                }
            )
        )


if __name__ == "__main__":
    smoke()
