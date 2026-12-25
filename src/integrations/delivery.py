"""Durable outbound deliveries and explicit reconciliation."""

import hashlib
import json
import os

import integrations
from domain.config import active_profiles, profile_version
from domain.dashboard import _url
from domain.decision import is_open
from storage import complete, enqueue, fail, mark_sending, reconcile, transaction


def approved_snapshot(data):
    job = json.loads(data)
    for field in ("history", "collected_at", "last_seen_at"):
        job.pop(field, None)
    encoded = json.dumps(job, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _job(db, job_id):
    row = db.execute("SELECT data FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise ValueError("Vaga não encontrada")
    return json.loads(row["data"])


def _open_reviews(db, job_id):
    return (
        db.execute(
            "SELECT 1 FROM reviews WHERE job_id=? AND action IS NULL LIMIT 1", (job_id,)
        ).fetchone()
        is not None
    )


def schedule(db, job_id, now, *, approved_data=None, approved_profiles=None):
    """Queue one Discord alert per eligible opening."""
    with transaction(db):
        job = _job(db, job_id)
        if _open_reviews(db, job_id):
            raise ValueError("Vaga possui revisão aberta")
        if (
            job.get("decision") != "notify"
            and not (
                approved_data is not None
                and job.get("ingest_origin") in ("offline", "firecrawl")
                and job.get("decision") == "keep"
            )
        ) or not is_open(job, now):
            return
        db.execute(
            "INSERT INTO deliveries(job_id,channel,event,state) VALUES(?,'discord','opening','pending') ON CONFLICT(job_id,channel,event) DO NOTHING",
            (job_id,),
        )
        old = db.execute(
            "SELECT * FROM deliveries WHERE job_id=? AND channel='discord' AND event='opening'",
            (job_id,),
        ).fetchone()
        if (
            old
            and old["state"] == "review"
            and old["attempts"] == 0
            and approved_data is not None
            and job.get("decision") in ("notify", "keep")
            and job.get("registration_open") is not False
            and not job.get("deadline_conflict")
            and approved_snapshot(approved_data) == approved_snapshot(json.dumps(job))
            and db.execute(
                "SELECT 1 FROM tasks WHERE stage='deliver' AND key=? AND state='completed' AND json_extract(payload,'$.approved_hash') IS NOT NULL LIMIT 1",
                (str(old["id"]),),
            ).fetchone()
        ) or (
            # A collected job suspended before any attempt is eligible once more.
            old
            and old["state"] == "review"
            and old["attempts"] == 0
            and approved_data is None
            and job.get("ingest_origin") == "firecrawl"
        ):
            db.execute(
                "UPDATE deliveries SET state='pending',reason=NULL WHERE id=?",
                (old["id"],),
            )
        delivery = db.execute(
            "SELECT id FROM deliveries WHERE job_id=? AND channel='discord' AND event='opening' AND state='pending'",
            (job_id,),
        ).fetchone()
        if delivery:
            before = db.total_changes
            enqueue(
                db,
                "deliver",
                str(delivery["id"]),
                {
                    "source_id": job["source_id"],
                    "delivery_id": delivery["id"],
                    **(
                        {
                            "approved_hash": approved_snapshot(approved_data),
                            "approved_profiles": approved_profiles,
                        }
                        if approved_data is not None
                        else {}
                    ),
                },
                now,
            )
            return db.total_changes > before
        return False


def dispatch(db, task, clock, profiles=None, source=None):
    """Dispatch a reserved task; missing configuration raises before any write."""
    payload = json.loads(task["payload"])
    delivery = db.execute(
        "SELECT * FROM deliveries WHERE channel='discord' AND id=?",
        (payload["delivery_id"],),
    ).fetchone()
    if task["stage"] != "deliver" or delivery is None:
        raise ValueError("Tarefa de entrega inválida")
    job = _job(db, delivery["job_id"])
    if payload["source_id"] != job["source_id"] or task["key"] != str(delivery["id"]):
        raise ValueError("Tarefa de entrega inválida")
    if not os.environ.get("DISCORD_WEBHOOK_URL", "").strip():
        raise ValueError("Configuração ausente: DISCORD_WEBHOOK_URL")
    now = clock()
    with transaction(db):
        job = _job(db, delivery["job_id"])
        # A replaced document must be analyzed before its older opening can be sent.
        stale = db.execute(
            """SELECT 1 FROM job_versions j
            JOIN versions v ON v.id=j.version_id JOIN documents d ON d.id=v.document_id
            WHERE j.job_id=? AND NOT EXISTS (
                SELECT 1 FROM job_versions current WHERE current.job_id=j.job_id
                AND current.version_id=d.current_version_id) LIMIT 1""",
            (delivery["job_id"],),
        ).fetchone()
        if profiles is None and "approved_hash" in payload:
            complete(db, task, now)
            db.execute(
                "UPDATE deliveries SET state='review',reason='Perfis indisponíveis' WHERE id=?",
                (delivery["id"],),
            )
            return
        if (
            ("approved_hash" in payload or job.get("ingest_origin"))
            and source is not None
            and _url(job.get("source_url"), source.get("allowed_domains", [])) is None
        ):
            complete(db, task, now)
            db.execute(
                "UPDATE deliveries SET state='review',reason='Domínio da vaga não permitido' WHERE id=?",
                (delivery["id"],),
            )
            return
        if profiles is not None:
            versions = {
                p["id"]: profile_version(p)
                for p in active_profiles(profiles, job["source_id"])
            }
            if versions != (
                payload.get("approved_profiles")
                if "approved_hash" in payload
                else job.get("profile_versions")
            ):
                complete(db, task, now)
                db.execute(
                    "UPDATE deliveries SET reason='Perfil alterado, reprocessar' WHERE id=?",
                    (delivery["id"],),
                )
                if versions and job.get("version_id"):
                    version_id = job["version_id"]
                    enqueue(
                        db,
                        "analyze",
                        str(version_id),
                        {"source_id": job["source_id"], "version_id": version_id},
                        now,
                    )
                return
        if stale:
            complete(db, task, now)
            db.execute(
                "UPDATE deliveries SET reason='Aguardando análise da versão atual' WHERE id=?",
                (delivery["id"],),
            )
            return
        valid = (
            (
                job.get("decision") == "notify"
                or (
                    "approved_hash" in payload
                    and job.get("ingest_origin") in ("offline", "firecrawl")
                    and job.get("decision") == "keep"
                )
            )
            and is_open(job, now)
            and not _open_reviews(db, delivery["job_id"])
            and (
                "approved_hash" not in payload
                or (
                    approved_snapshot(
                        db.execute(
                            "SELECT data FROM jobs WHERE id=?", (delivery["job_id"],)
                        ).fetchone()["data"]
                    )
                    == payload["approved_hash"]
                    and job.get("registration_open") is not False
                    and not job.get("deadline_conflict")
                )
            )
        )
        current = db.execute(
            "SELECT state FROM deliveries WHERE id=?", (delivery["id"],)
        ).fetchone()["state"]
        if current != "pending":
            raise ValueError("Entrega não está pendente")
        if not valid:
            complete(db, task, now)
            db.execute(
                "UPDATE deliveries SET state='review',reason='Entrega suspensa por decisão, prazo ou revisão' WHERE id=?",
                (delivery["id"],),
            )
            return
        mark_sending(db, task, now)
        db.execute(
            "UPDATE deliveries SET state='sending',attempts=attempts+1 WHERE id=?",
            (delivery["id"],),
        )
    try:
        reference = integrations.notify(job)
        if not isinstance(reference, str) or not reference.strip():
            raise integrations.UncertainError("Resposta sem identificação")
    except integrations.UncertainError:
        with transaction(db):
            _uncertain(db, task, clock())
            db.execute(
                "UPDATE deliveries SET state='uncertain',reason='Envio sem confirmação' WHERE id=?",
                (delivery["id"],),
            )
        return
    except integrations.RetryableError as exc:
        delay = None if exc.retry_after is None else max(30, exc.retry_after)
        with transaction(db):
            fail(db, task, clock(), "Falha temporária", delay=delay)
            state = db.execute(
                "SELECT state FROM tasks WHERE id=?", (task["id"],)
            ).fetchone()["state"]
            db.execute(
                "UPDATE deliveries SET state=?,reason=? WHERE id=?",
                (
                    "review" if state == "review" else "pending",
                    "Falha temporária",
                    delivery["id"],
                ),
            )
        return
    except ValueError:
        with transaction(db):
            fail(db, task, clock(), "Entrega exige revisão", max_attempts=1)
            db.execute(
                "UPDATE deliveries SET state='review',reason='Entrega exige revisão' WHERE id=?",
                (delivery["id"],),
            )
        return
    now = clock()
    with transaction(db):
        complete(db, task, now)
        db.execute(
            "UPDATE deliveries SET state='confirmed',remote_reference=?,reason=NULL WHERE id=?",
            (reference, delivery["id"]),
        )


def _uncertain(db, task, now):
    result = db.execute(
        "UPDATE tasks SET state='uncertain',owner=NULL,lease_until=NULL,updated_at=? WHERE id=? AND owner=? AND attempts=? AND state='sending' AND lease_until>?",
        (now, task["id"], task["owner"], task["attempts"], now),
    )
    if result.rowcount != 1:
        raise ValueError("Reserva expirada")


def reconcile_delivery(db, delivery_id, now, reference, author, reason):
    """Resolve uncertain delivery with remote ID or documented proven absence.

    A pending delivery is accepted only with the ID of a message already sent.
    """
    if (
        not isinstance(author, str)
        or not author.strip()
        or not isinstance(reason, str)
        or not reason.strip()
    ):
        raise ValueError("Autor e motivo obrigatórios")
    if reference is not None and (
        not isinstance(reference, str) or not reference.strip()
    ):
        raise ValueError("Referência inválida")
    with transaction(db):
        delivery = db.execute(
            "SELECT * FROM deliveries WHERE channel='discord' AND id=?", (delivery_id,)
        ).fetchone()
        if delivery is None or delivery["state"] not in (
            "uncertain",
            "sending",
            "pending",
        ):
            raise ValueError("Entrega não está incerta")
        if delivery["state"] == "pending":
            # A restored backup may hold alerts that were already sent.
            if reference is None:
                raise ValueError("Entrega pendente exige a referência da mensagem")
            db.execute(
                "UPDATE tasks SET state='uncertain',updated_at=? WHERE stage='deliver' AND key=? AND state='pending'",
                (now, str(delivery_id)),
            )
        task = db.execute(
            "SELECT id FROM tasks WHERE stage='deliver' AND key=? AND state='uncertain'",
            (str(delivery_id),),
        ).fetchone()
        if task is not None:
            reconcile(db, task["id"], now, confirmed=reference is not None)
        elif (
            delivery["state"] != "pending"
            or db.execute(
                "SELECT 1 FROM tasks WHERE stage='deliver' AND key=? AND state IN ('running','sending')",
                (str(delivery_id),),
            ).fetchone()
        ):
            raise ValueError("Reserva ainda não está incerta")
        db.execute(
            "UPDATE deliveries SET state=?,remote_reference=?,reason=? WHERE id=?",
            ("confirmed" if reference else "pending", reference, reason, delivery_id),
        )
        db.execute(
            "INSERT INTO reviews(job_id,reason,author,action,acted_at) VALUES(?,?,?,'reconcile',?)",
            (delivery["job_id"], reason, author, now),
        )
