"""Local review operations; all approval changes commit with their task."""

import json
import re
from urllib.parse import urlsplit, urlunsplit

from domain.decision import is_open
from integrations.delivery import schedule
from storage import transaction


def _safe(value):
    if not isinstance(value, str):
        return None
    value = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "[removido]", value)
    return re.sub(r"(?<!\d)(?:\+?\d[\s().-]*){10,13}(?!\d)", "[removido]", value)[:500]


def _details(data):
    try:
        job = json.loads(data) if data else {}
        if not isinstance(job, dict):
            return None, None
        url = urlsplit(job.get("source_url") or "")
        origin = (
            urlunsplit((url.scheme, url.hostname or "", url.path, "", ""))
            if url.scheme in ("http", "https")
            else None
        )
        return _safe(job.get("role")), _safe(origin)
    except (ValueError, TypeError):
        return None, None


def list_pending(db):
    """Return review, task and delivery IDs qualified by type."""
    result = []
    for row in db.execute(
        "SELECT r.id,r.reason,j.data FROM reviews r LEFT JOIN jobs j ON j.id=r.job_id WHERE r.action IS NULL ORDER BY r.id"
    ):
        role, origin = _details(row["data"])
        result.append(
            {
                "type": "review",
                "id": row["id"],
                "reason": _safe(row["reason"]),
                "role": role,
                "origin": origin,
            }
        )
    for row in db.execute(
        "SELECT id,stage FROM tasks WHERE state='review' ORDER BY id"
    ):
        result.append(
            {
                "type": "task",
                "id": row["id"],
                "reason": "Falha na etapa " + _safe(row["stage"]),
                "role": None,
                "origin": None,
            }
        )
    for row in db.execute(
        "SELECT d.id,d.state,d.reason,j.data FROM deliveries d JOIN jobs j ON j.id=d.job_id WHERE d.state IN ('review','uncertain','sending') ORDER BY d.id"
    ):
        role, origin = _details(row["data"])
        result.append(
            {
                "type": "delivery",
                "id": row["id"],
                "reason": _safe(row["reason"]) or "Envio sem confirmação",
                "role": role,
                "origin": origin,
            }
        )
    return result


def resolve(db, review_id, action, author, reason, now):
    """Approve a verifiably eligible job or archive it, preserving review reason."""
    if (
        action not in ("approve", "archive")
        or not isinstance(author, str)
        or not author.strip()
        or not isinstance(reason, str)
        or not reason.strip()
    ):
        raise ValueError("Ação, autor e motivo válidos são obrigatórios")
    with transaction(db):
        row = db.execute(
            "SELECT r.*,j.data,j.identity_key FROM reviews r LEFT JOIN jobs j ON j.id=r.job_id WHERE r.id=? AND r.action IS NULL",
            (review_id,),
        ).fetchone()
        if row is None or (row["data"] is None and action == "approve"):
            raise ValueError("Revisão ou vaga não encontrada")
        job = json.loads(row["data"] or "{}")
        if action == "approve":
            if (
                job.get("decision") != "review"
                or type(job.get("score")) not in (int, float)
                or job["score"] < 40
                or job.get("manual_eligible") is not True
                or not job.get("identity_key")
                or job["identity_key"] != row["identity_key"]
                or job.get("publication_type") != "abertura"
                or not job.get("deadline")
                or not is_open(job, now)
            ):
                raise ValueError("Vaga não pode ser aprovada")
            if db.execute(
                "SELECT 1 FROM reviews WHERE job_id=? AND action IS NULL AND id<>?",
                (row["job_id"], review_id),
            ).fetchone():
                raise ValueError("Vaga possui outras revisões abertas")
            if db.execute(
                "SELECT 1 FROM deliveries WHERE job_id=? AND state IN ('review','uncertain','sending')",
                (row["job_id"],),
            ).fetchone():
                raise ValueError("Vaga possui entrega pendente de reconciliação")
            job["decision"] = "import"
        else:
            job["decision"] = "archive"
        db.execute(
            "UPDATE jobs SET data=? WHERE id=?",
            (json.dumps(job, ensure_ascii=False), row["job_id"]),
        )
        db.execute(
            "UPDATE reviews SET author=?,resolution=?,action=?,acted_at=? WHERE id=?",
            (author.strip(), reason.strip(), action, now, review_id),
        )
        if action == "approve":
            schedule(db, row["job_id"], now)
