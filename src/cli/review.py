"""Local review operations; all approval changes commit with their task."""

import json
import math
import re
from urllib.parse import urlsplit, urlunsplit

from domain.decision import is_open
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


def _evidence(db, job_id, evidence_id=None):
    rows = db.execute(
        "SELECT id,page,excerpt,method,error FROM evidence WHERE (job_id IS NOT NULL AND job_id=?) OR id=? ORDER BY id",
        (job_id, evidence_id),
    )
    return [
        {
            "id": row["id"],
            "page": row["page"],
            "excerpt": _safe(row["excerpt"]),
            "method": _safe(row["method"]),
            "error": _safe(row["error"]),
        }
        for row in rows
    ]


def _deliveries(db, job_id):
    return [
        dict(row)
        for row in db.execute(
            "SELECT id,channel,state FROM deliveries WHERE channel='discord' AND job_id=? ORDER BY id",
            (job_id,),
        )
    ]


def list_pending(db):
    """Return sanitized review, task and delivery IDs qualified by type."""
    result = []
    for row in db.execute(
        """SELECT r.id,r.reason,r.job_id,r.evidence_id,j.data,d.canonical_url
        FROM reviews r LEFT JOIN jobs j ON j.id=r.job_id
        LEFT JOIN evidence e ON e.id=r.evidence_id
        LEFT JOIN versions v ON v.id=e.version_id
        LEFT JOIN documents d ON d.id=v.document_id
        WHERE r.action IS NULL ORDER BY r.id"""
    ):
        role, origin = _details(row["data"])
        if not origin and row["canonical_url"]:
            _, origin = _details(json.dumps({"source_url": row["canonical_url"]}))
        result.append(
            {
                "type": "review",
                "id": row["id"],
                "reason": _safe(row["reason"]),
                "role": role,
                "origin": origin,
                "evidence": _evidence(db, row["job_id"], row["evidence_id"]),
                "deliveries": _deliveries(db, row["job_id"]),
            }
        )
    for row in db.execute(
        "SELECT id,stage,payload,last_error FROM tasks WHERE state='review' AND stage<>'deliver' ORDER BY id"
    ):
        try:
            payload = json.loads(row["payload"])
            source_id = payload.get("source_id") if isinstance(payload, dict) else None
        except (TypeError, ValueError):
            source_id = None
        error = row["last_error"] or ""
        diagnostic = (
            error
            if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,100}", error)
            else "Falha registrada"
        )
        result.append(
            {
                "type": "task",
                "id": row["id"],
                "reason": "Falha na etapa " + _safe(row["stage"]),
                "role": None,
                "origin": None,
                "source_id": _safe(source_id),
                "diagnostic": diagnostic,
            }
        )
    for row in db.execute(
        "SELECT d.id,d.job_id,d.channel,d.state,d.reason,j.data FROM deliveries d JOIN jobs j ON j.id=d.job_id WHERE d.channel='discord' AND d.state IN ('review','uncertain','sending') ORDER BY d.id"
    ):
        role, origin = _details(row["data"])
        result.append(
            {
                "type": "delivery",
                "id": row["id"],
                "reason": _safe(row["reason"]) or "Envio sem confirmação",
                "role": role,
                "origin": origin,
                "channel": row["channel"],
                "state": row["state"],
                "evidence": _evidence(db, row["job_id"]),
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
                or not math.isfinite(job["score"])
                or job["score"] <= 0
                or job.get("manual_eligible") is not True
                or not job.get("identity_key")
                or job["identity_key"] != row["identity_key"]
                or job.get("publication_type") not in ("abertura", "retificacao", None)
                or job.get("registration_open") is False
                # Without a deadline, the operator vouches for the registration.
                or not is_open(
                    {**job, "deadline": job.get("deadline") or "9999-12-31"}, now
                )
            ):
                raise ValueError("Vaga não pode ser aprovada")
            if db.execute(
                "SELECT 1 FROM reviews WHERE job_id=? AND action IS NULL AND id<>?",
                (row["job_id"], review_id),
            ).fetchone():
                raise ValueError("Vaga possui outras revisões abertas")
            if db.execute(
                "SELECT 1 FROM deliveries WHERE channel='discord' AND job_id=? AND state IN ('uncertain','sending')",
                (row["job_id"],),
            ).fetchone():
                raise ValueError("Vaga possui entrega pendente de reconciliação")
            # Approval never notifies: "keep" is not eligible for a delivery.
            job.update(decision="keep", publication_type="abertura")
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
