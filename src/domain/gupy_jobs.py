"""Dentist vacancies from public Gupy job pages collected with Firecrawl."""

import re
import unicodedata
from datetime import date

from domain.decision import PII

PUBLIC_JOB = re.compile(r"https://[a-z0-9-]+\.gupy\.io/jobs/[0-9]{1,16}")
MONTHS = [
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
]


def job_url(value: str) -> str | None:
    url = value.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    return url if PUBLIC_JOB.fullmatch(url) else None


def _norm(value: str) -> str:
    return "".join(
        char
        for char in unicodedata.normalize("NFKD", value.casefold())
        if not unicodedata.combining(char)
    )


def _deadline(markdown):
    match = re.search(
        r"(?im)^Inscrições abertas até (\d{1,2}) de (\w+) de (\d{4})\s*$", markdown
    )
    if match:
        day, month, year = match.groups()
        return date(int(year), MONTHS.index(month.lower()) + 1, int(day)).isoformat()
    return None


def parse_job(
    url: str,
    data: dict,
    cities: list[str],
    keywords: list[str],
    *,
    dental_only: bool = True,
) -> dict | None:
    meta, markdown = data["metadata"], data["markdown"]
    for key in ("url", "canonicalUrl"):
        if meta.get(key) and (
            not isinstance(meta[key], str) or job_url(meta[key]) != url
        ):
            raise ValueError("Página redirecionada para outra URL")
    records = meta.get("jsonLd", [])
    if isinstance(records, dict):
        records = [records]
    if not isinstance(records, list):
        raise TypeError("JSON-LD inválido")
    jobs = [
        v for v in records if isinstance(v, dict) and v.get("@type") == "JobPosting"
    ]
    if len(jobs) != 1:
        raise ValueError("Página sem anúncio individual em JSON-LD")
    job = jobs[0]
    title = job.get("title")
    if not isinstance(title, str) or PII.search(title):
        raise ValueError("Título inválido")
    title = " ".join(title.split())
    role = re.split(r"\s*[|–—]\s*|\s+-\s+", title, maxsplit=1)[0].strip()
    normalized = _norm(role)
    if dental_only and not re.match(
        r"^(?:cirurgiao?[- ]+)?(?:dentista|odontolog[oa]|odontopediatra)\b", normalized
    ):
        return None
    if not any(re.search(rf"\b{re.escape(_norm(k))}\b", normalized) for k in keywords):
        return None
    location = job.get("jobLocation")
    address = location.get("address") if isinstance(location, dict) else None
    if not isinstance(address, dict):
        raise TypeError("Anúncio sem endereço estruturado")
    if address.get("addressRegion") not in ("RS", "Rio Grande do Sul"):
        return None
    city = next(
        (c for c in cities if _norm(c) == _norm(str(address.get("addressLocality")))),
        None,
    )
    if not city:
        return None

    def field(label):
        match = re.search(rf"(?m)^{label}:[ \t]+([^\n]{{1,80}})$", markdown)
        return match[1].strip() if match and not PII.search(match[1]) else None

    org = job.get("hiringOrganization")
    employer = org.get("name") if isinstance(org, dict) else None
    visible = _deadline(markdown)
    structured = job.get("validThrough")
    if structured:
        try:
            structured = date.fromisoformat(str(structured)[:10]).isoformat()
        except ValueError:
            structured = None
    closed = re.search(
        r"(?im)^(?:inscrições encerradas|vaga encerrada|applications closed)\b",
        markdown,
    )
    return {
        "role": role,
        "city": city,
        "state": "RS",
        "employer": employer
        if isinstance(employer, str) and not PII.search(employer)
        else None,
        "modality": field("Modelo de trabalho"),
        "contract": field("Tipo de vaga"),
        # Validated by normalize, which drops an unusable date and keeps the job.
        "published_on": str(job["datePosted"])[:10] if job.get("datePosted") else None,
        # The portal metadata often differs from the deadline shown to candidates.
        "deadline": visible or structured,
        "deadline_conflict": False,
        "registration_open": False if closed else None,
        "source_url": url,
        "external_id": url.rsplit("/", 1)[1],
        "evidence": {
            "title": title[:180],
            "page_deadline": visible,
            "json_ld_valid_through": structured,
        },
    }
