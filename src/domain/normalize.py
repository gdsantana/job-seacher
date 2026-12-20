"""Project supported offline reports into public opportunity fields."""

import math
import re
from datetime import date, datetime, time
from urllib.parse import urlsplit

from domain.dashboard import _text, _url
from domain.decision import TZ

_FIELDS = (
    "role",
    "employer",
    "city",
    "state",
    "modality",
    "contract",
    "published_on",
    "weekly_hours",
    "salary_brl",
    "deadline",
    "registration_start",
    "deadline_conflict",
    "registration_open",
    "notice_id",
    "role_code",
    "specialty",
)


def _date(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.isoformat()


def normalize(report: dict, sources: list[dict]) -> list[dict]:
    try:
        if not isinstance(report, dict) or not isinstance(sources, list):
            raise TypeError
        if ("jobs" in report and "opportunities" in report) or (
            "map" in report and "listing_url" in report
        ):
            raise ValueError
        if report.get("source_id") == "prefeitura_poa" and isinstance(
            report.get("opportunities"), list
        ):
            source_id, items = "prefeitura_poa", report["opportunities"]
        elif isinstance(report.get("jobs"), list) and isinstance(
            report.get("map"), dict
        ):
            source_id, items = "gupy", report["jobs"]
        elif isinstance(report.get("jobs"), list) and "listing_url" in report:
            source_id, items = "sesc_rs", report["jobs"]
        else:
            raise ValueError
        if "source_id" in report and report["source_id"] != source_id:
            raise ValueError
        matches = [
            s for s in sources if isinstance(s, dict) and s.get("id") == source_id
        ]
        if len(matches) != 1 or not isinstance(matches[0].get("allowed_domains"), list):
            raise ValueError
        domains = matches[0]["allowed_domains"]
        if not domains or not all(isinstance(d, str) and d for d in domains):
            raise ValueError

        def url(value):
            if (
                not _url(value, domains)
                or urlsplit(value).query
                or urlsplit(value).fragment
            ):
                raise ValueError
            return value

        if source_id == "gupy":
            url(report["map"]["board"])
        elif source_id == "sesc_rs":
            url(report["listing_url"])
        else:
            url(report["source_url"])
        if "collected_at" in report:
            stamp = datetime.fromisoformat(report["collected_at"])
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                raise ValueError
        else:
            stamp = datetime.combine(date.fromisoformat(report["as_of"]), time.min, TZ)
        output = []
        for item in items:
            if not isinstance(item, dict):
                raise TypeError
            job = {
                k: item.get(k)
                for k in _FIELDS
                if k != "registration_start" or k in item
            }
            for key in ("role", "employer", "city", "state"):
                if key == "state" and source_id == "sesc_rs" and key not in item:
                    job[key] = "RS"
                if not _text(job[key]) or _text(job[key]) != job[key]:
                    raise ValueError
            for key in ("modality", "contract", "notice_id", "role_code", "specialty"):
                if job[key] is not None and _text(job[key]) != job[key]:
                    raise ValueError
            job["source_id"] = source_id
            job["source_url"] = url(
                report["source_url"]
                if source_id == "prefeitura_poa"
                else item["source_url"]
            )
            job["publication_type"] = item.get("publication_type", "abertura")
            if job["publication_type"] != "abertura":
                raise ValueError
            if source_id != "prefeitura_poa":
                external_id = item["external_id"]
                if not isinstance(external_id, str) or not re.fullmatch(
                    r"[0-9]+", external_id
                ):
                    raise ValueError
                job["external_id"] = external_id
                path = urlsplit(job["source_url"]).path
                if source_id == "gupy" and path != f"/jobs/{external_id}":
                    raise ValueError
                if source_id == "sesc_rs" and (
                    not path.startswith("/vaga/vagas-disponiveis/")
                    or not job["employer"].upper().startswith("SESC")
                    or job["state"] != "RS"
                ):
                    raise ValueError
            elif not job["notice_id"] or not job["role_code"]:
                raise ValueError
            for key in ("deadline", "published_on"):
                job[key] = _date(job[key])
            if "registration_start" in item:
                if not isinstance(item["registration_start"], str):
                    raise ValueError
                job["registration_start"] = date.fromisoformat(
                    item["registration_start"]
                ).isoformat()
            for key in ("deadline_conflict", "registration_open"):
                if job[key] is not None and type(job[key]) is not bool:
                    raise ValueError
            if job["deadline_conflict"]:
                job["deadline"] = None
            salary = job["salary_brl"]
            if source_id == "sesc_rs" and salary is None and item.get("remuneration"):
                raw = item["remuneration"]
                if not isinstance(raw, str) or not re.fullmatch(
                    r"R\$\s*(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+),[0-9]{2}", raw
                ):
                    raise ValueError
                salary = float(
                    raw.split("$", 1)[1].strip().replace(".", "").replace(",", ".")
                )
            if salary is not None and (
                type(salary) not in (int, float)
                or not math.isfinite(salary)
                or not 0 <= salary <= 1_000_000_000
            ):
                raise ValueError
            job["salary_brl"] = salary
            if job["weekly_hours"] is not None and (
                type(job["weekly_hours"]) not in (int, float)
                or not 0 < job["weekly_hours"] <= 168
            ):
                raise ValueError
            job["collected_at"] = stamp.isoformat()
            output.append(job)
        return output
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        raise ValueError("Relatório offline inválido") from None
