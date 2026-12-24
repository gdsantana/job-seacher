"""Read-only projection of stored opportunities for the dashboard."""

import html
import json
import math
import re
import sqlite3
from datetime import date, datetime, time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from domain.decision import PII, PUBLICATIONS, TZ, _deadline, _norm, is_open
from domain.gupy_jobs import PUBLIC_JOB

_PUBLIC_QUERY_IDS = {"id", "jobid", "vaga", "vagaid", "vaga_id", "job_id"}
_UUID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
    re.IGNORECASE,
)
STALE_INTERVALS = 3


def _text(value):
    if not isinstance(value, str):
        return None
    value = html.unescape(re.sub(r"<[^>]*>", "", value)).strip()
    if (
        not value
        or PII.search(value)
        or re.search(
            r"(?i)\b(cpf|token|senha|password|secret|candidato)\b|https?://", value
        )
    ):
        return None
    return " ".join(value.split())[:300]


def _url(value, domains):
    if not isinstance(value, str) or "\\" in value or any(ord(c) < 33 for c in value):
        return None
    try:
        url = urlsplit(value)
        host = (url.hostname or "").lower().rstrip(".")
        if (
            url.scheme not in ("http", "https")
            or not host
            or url.username is not None
            or url.password
            or url.port not in (None, 80, 443)
            or host not in {d.lower().rstrip(".") for d in domains}
        ):
            return None
        public_gupy_job = PUBLIC_JOB.fullmatch(
            urlunsplit((url.scheme, url.netloc, url.path, "", ""))
        )
        if (PII.search(url.path) and not public_gupy_job) or re.search(
            r"(?i)(token|senha|password|secret|candidato|cpf)", url.path
        ):
            return None
        query = [
            (key, value)
            for key, value in parse_qsl(url.query, keep_blank_values=False)
            if key.lower() in _PUBLIC_QUERY_IDS
            and (re.fullmatch(r"[0-9]{1,9}", value) or _UUID.fullmatch(value))
        ]
        return urlunsplit((url.scheme, url.netloc, url.path, urlencode(query), ""))
    except ValueError:
        return None


def _instant(value):
    """Convert stored Unix seconds, tolerating absent or corrupted values."""
    if type(value) not in (int, float):
        return None
    try:
        return datetime.fromtimestamp(value, TZ).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return None


def _source_status(success, attempt, failed, interval, now):
    if success is None:
        return "failing" if failed else "never"
    if failed and attempt is not None and attempt > success:
        return "failing"
    if interval and now - success > STALE_INTERVALS * 60 * interval:
        return "stale"
    return "partial" if failed else "ok"


def list_sources(db: sqlite3.Connection, sources: list[dict], now: float) -> list[dict]:
    """Collection health of enabled sources, without the stored diagnostic."""
    stored = {
        row["id"]: row
        for row in db.execute(
            "SELECT id,last_success,last_attempt,last_error FROM sources"
        )
    }
    output = []
    for source in sources:
        if not source.get("enabled"):
            continue
        row = stored.get(source["id"])
        success, attempt = (
            (value if _instant(value) else None)
            for value in (
                (row["last_success"], row["last_attempt"]) if row else (None, None)
            )
        )
        output.append(
            {
                "id": source["id"],
                "name": _text(source.get("name")) or source["id"],
                "last_success": _instant(success),
                "last_attempt": _instant(attempt),
                "status": _source_status(
                    success,
                    attempt,
                    bool(row and row["last_error"]),
                    source.get("interval_minutes"),
                    now,
                ),
            }
        )
    return output


def list_jobs(db: sqlite3.Connection, sources: list[dict], now: float) -> list[dict]:
    return project_jobs(db, sources, now)[0]


def project_jobs(
    db: sqlite3.Connection, sources: list[dict], now: float
) -> tuple[list[dict], int]:
    """Return visible jobs and how many were hidden as invalid or private.

    Jobs left out on purpose (archived, other publication types, sources no
    longer configured) are not part of the count.
    """
    configured = {s["id"]: s for s in sources}
    output = []
    hidden = 0
    query = """SELECT j.id, j.data,
        EXISTS(SELECT 1 FROM reviews r WHERE r.job_id=j.id AND r.action='archive') archived,
        EXISTS(SELECT 1 FROM reviews r WHERE r.job_id=j.id AND r.action='approve') approved,
        EXISTS(SELECT 1 FROM reviews r WHERE r.job_id=j.id AND r.action IS NULL) pending,
        EXISTS(SELECT 1 FROM match_history h JOIN matches m ON m.id=h.match_id
               WHERE m.job_id=j.id AND h.decision IN ('keep','notify','import','import_and_notify')) accepted,
        EXISTS(SELECT 1 FROM job_versions vj JOIN versions v ON v.id=vj.version_id
               JOIN documents d ON d.id=v.document_id WHERE vj.job_id=j.id
               AND d.current_version_id != vj.version_id AND NOT EXISTS
               (SELECT 1 FROM job_versions n WHERE n.job_id=j.id AND n.version_id=d.current_version_id)) outdated
        FROM jobs j"""
    for row in db.execute(query):
        if row["archived"]:
            continue
        try:
            job = json.loads(row["data"])
            source = configured.get(job["source_id"])
            if not source:
                continue
            publication = _norm(job.get("publication_type", "")).replace("_", " ")
            if publication not in (
                "abertura",
                "retificacao",
                "inscricoes encerradas",
            ):
                hidden += publication not in PUBLICATIONS
                continue
            decision = {"import": "keep", "import_and_notify": "notify"}.get(
                job.get("decision"), job.get("decision")
            )
            accepted = (
                decision in ("keep", "notify") or row["approved"] or row["accepted"]
            )
            try:
                deadline = _deadline(job.get("deadline"))
            except (ValueError, TypeError):
                deadline = None
            try:
                start = _deadline(job.get("registration_start"))
            except (ValueError, TypeError):
                start = None
            before_start = start is not None and datetime.fromtimestamp(
                now, TZ
            ).date() < (start.date() if isinstance(start, datetime) else start)
            expired = (
                deadline is not None and not is_open(job, now) and not before_start
            )
            if decision not in ("keep", "notify", "review") and not (
                accepted
                and (
                    publication == "inscricoes encerradas"
                    or (expired and job.get("reason") == "inscrições encerradas")
                )
            ):
                hidden += decision != "archive"
                continue
            url = _url(job.get("source_url"), source.get("allowed_domains", []))
            if (
                not url
                or not _text(source.get("name"))
                or not all(
                    _text(job.get(k)) for k in ("role", "employer", "city", "state")
                )
            ):
                hidden += 1
                continue
            outdated = row["outdated"]
            pending = row["pending"]
            # Only an operator can open a job whose publication has no deadline.
            undated = bool(not job.get("deadline") and row["approved"])
            if job.get("deadline_conflict") or outdated or pending or before_start:
                status = "review"
            elif (
                job.get("registration_open") is False
                or publication == "inscricoes encerradas"
                or (expired and accepted)
            ):
                status = "closed"
            elif (
                not (deadline or undated)
                or decision == "review"
                or publication != "abertura"
                or expired
            ):
                status = "review"
            else:
                status = "open"
            salary = job.get("salary_brl")
            if (
                type(salary) not in (int, float)
                or not 0 <= salary <= 1_000_000_000
                or not math.isfinite(salary)
            ):
                salary = None
            result = {
                k: _text(job.get(k))
                for k in ("role", "employer", "city", "state", "modality", "contract")
            }
            result.update(
                id=str(row["id"]),
                source=_text(source["name"]),
                source_url=url,
                status=status,
                deadline=deadline.isoformat() if deadline else None,
                salary_brl=salary,
                note=(
                    "Prazo divergente. Confira a publicação."
                    if job.get("deadline_conflict")
                    else "Inscrições começam em " + start.isoformat() + "."
                    if status == "review" and before_start
                    else "Ausente na última coleta. Confira a publicação."
                    if status == "review" and job.get("missing_since")
                    else "Prazo não informado. Confira a publicação."
                    if status == "open" and undated
                    else {
                        "open": "Inscrições abertas.",
                        "review": "Confira a publicação.",
                        "closed": "Inscrições encerradas.",
                    }[status]
                ),
            )
            sort_date = (
                datetime.combine(deadline, time.max, TZ)
                if isinstance(deadline, date) and not isinstance(deadline, datetime)
                else deadline
            )
            order = 0
            if status == "open":
                order = sort_date.timestamp() if sort_date else math.inf
            output.append(
                (
                    {"open": 0, "review": 1, "closed": 2}[status],
                    order,
                    row["id"],
                    result,
                )
            )
        except (ValueError, TypeError, AttributeError, KeyError):
            hidden += 1
    return [item[-1] for item in sorted(output, key=lambda item: item[:3])], hidden
