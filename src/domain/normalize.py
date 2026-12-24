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
    "deadline_conflict",
    "registration_open",
    "notice_id",
    "role_code",
    "specialty",
)
_TEXTS = (
    "role",
    "employer",
    "city",
    "state",
    "modality",
    "contract",
    "notice_id",
    "role_code",
    "specialty",
)
_INVALID = (ValueError, TypeError, KeyError, AttributeError, OverflowError)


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


def _public(value):
    if _text(value) != value:
        raise ValueError
    return value


def _hours(value):
    if type(value) not in (int, float) or not 0 < value <= 168:
        raise ValueError
    return value


def _salary(value):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0 <= value <= 1_000_000_000
    ):
        raise ValueError
    return value


def _remuneration(value):
    """Read a plain amount; ranges and free text do not state a single salary."""
    if not isinstance(value, str):
        raise TypeError
    if not re.fullmatch(
        r"R\$\s*(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+),[0-9]{2}", value.strip()
    ):
        return None
    amount = value.split("$", 1)[1].strip()
    return _salary(float(amount.replace(".", "").replace(",", ".")))


# Unusable values are dropped instead of losing the opening.
_OPTIONAL = {
    "modality": ("modalidade", _public),
    "contract": ("contrato", _public),
    "specialty": ("especialidade", _public),
    "weekly_hours": ("carga horária", _hours),
    "published_on": ("data de publicação", _date),
    "salary_brl": ("salário", _salary),
}


def normalize(report: dict, sources: list[dict], *, strict: bool = False) -> list[dict]:
    """Return the valid openings, appending what was lost to report["errors"].

    An unusable optional field becomes null and is only noted there. Free-text
    remuneration is expected, so it leaves no note.
    A report that is not recognized, or without any valid opening among those
    present, is an error. With strict, a single invalid opening is an error too.
    """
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
            sanitized = _url(value, domains)
            if not sanitized:
                raise ValueError
            return sanitized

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

        def project(item, notes):
            if not isinstance(item, dict):
                raise TypeError
            job = {k: item.get(k) for k in _FIELDS}
            for key in _TEXTS:
                if isinstance(job[key], str):
                    job[key] = " ".join(job[key].split())
            for key in ("role", "employer", "city", "state"):
                if key == "state" and source_id == "sesc_rs" and key not in item:
                    job[key] = "RS"
                if not _text(job[key]) or _text(job[key]) != job[key]:
                    raise ValueError
            identity = ["notice_id", "role_code"]
            if source_id == "prefeitura_poa":
                identity.append("specialty")
            for key in identity:
                if job[key] is not None:
                    _public(job[key])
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
            job["deadline"] = _date(job["deadline"])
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
            fields = dict(_OPTIONAL)
            if source_id == "sesc_rs" and job["salary_brl"] is None:
                job["salary_brl"] = item.get("remuneration")
                fields["salary_brl"] = ("salário", _remuneration)
            for key, (label, parse) in fields.items():
                try:
                    job[key] = None if job[key] in (None, "") else parse(job[key])
                except _INVALID:
                    if strict:
                        raise
                    job[key] = None
                    notes.append(
                        {
                            "source_url": job["source_url"],
                            "error": f"Campo opcional ignorado por valor inválido: {label}",
                        }
                    )
            job["collected_at"] = stamp.isoformat()
            return job

        output, lost = [], []
        for item in items:
            notes = []
            try:
                output.append(project(item, notes))
                lost.extend(notes)
            except _INVALID:
                if strict:
                    raise
                # The rejected value may be private, so only a public URL is kept.
                link = item.get("source_url") if isinstance(item, dict) else None
                lost.append(
                    {
                        "source_url": _url(link, domains),
                        "error": "Vaga descartada por dados inválidos",
                    }
                )
        if lost:
            if not output:
                raise ValueError
            if not isinstance(report.get("errors"), list):
                report["errors"] = []
            report["errors"].extend(lost)
        return output
    except _INVALID:
        raise ValueError("Relatório offline inválido") from None
