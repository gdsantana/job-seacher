"""Durable outbound deliveries and explicit reconciliation."""

import json
import os

import integrations
from domain.config import active_profiles, profile_version
from domain.decision import is_open
from storage import complete, enqueue, fail, mark_sending, reconcile, transaction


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


def _create(db, job_id, job, channel, now):
    db.execute(
        "INSERT INTO deliveries(job_id,channel,event,state) VALUES(?,?,'opening','pending') ON CONFLICT(job_id,channel,event) DO NOTHING",
        (job_id, channel),
    )
    delivery = db.execute(
        "SELECT * FROM deliveries WHERE job_id=? AND channel=? AND event='opening'",
        (job_id, channel),
    ).fetchone()
    if delivery["state"] == "pending":
        enqueue(
            db,
            "deliver",
            str(delivery["id"]),
            {"source_id": job["source_id"], "delivery_id": delivery["id"]},
            now,
        )


def schedule(db, job_id, now):
    """Schedule a valid opportunity, without duplicating active deliveries."""
    with transaction(db):
        job = _job(db, job_id)
        if _open_reviews(db, job_id):
            raise ValueError("Vaga possui revisão aberta")
        if job.get("decision") not in ("import", "import_and_notify") or not is_open(
            job, now
        ):
            return
        _create(db, job_id, job, "jobops", now)
        existing = db.execute(
            "SELECT state FROM deliveries WHERE job_id=? AND channel='jobops' AND event='opening'",
            (job_id,),
        ).fetchone()
        if existing["state"] == "confirmed" and job["decision"] == "import_and_notify":
            _create(db, job_id, job, "discord", now)


def dispatch(db, task, clock, profiles=None):
    """Dispatch a reserved task; missing configuration raises before any write."""
    payload = json.loads(task["payload"])
    delivery = db.execute(
        "SELECT * FROM deliveries WHERE id=?", (payload["delivery_id"],)
    ).fetchone()
    if task["stage"] != "deliver" or delivery is None:
        raise ValueError("Tarefa de entrega inválida")
    job = _job(db, delivery["job_id"])
    if payload["source_id"] != job["source_id"] or task["key"] != str(delivery["id"]):
        raise ValueError("Tarefa de entrega inválida")
    env = "JOBOPS_URL" if delivery["channel"] == "jobops" else "DISCORD_WEBHOOK_URL"
    if not os.environ.get(env, "").strip():
        raise ValueError("Configuração ausente: " + env)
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
        if profiles is not None:
            versions = {
                p["id"]: profile_version(p)
                for p in active_profiles(profiles, job["source_id"])
            }
            if versions != job.get("profile_versions"):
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
            job.get("decision") in ("import", "import_and_notify")
            and is_open(job, now)
            and not _open_reviews(db, delivery["job_id"])
        )
        if delivery["channel"] == "discord":
            valid = (
                valid
                and job["decision"] == "import_and_notify"
                and db.execute(
                    "SELECT 1 FROM deliveries WHERE job_id=? AND channel='jobops' AND event='opening' AND state='confirmed'",
                    (delivery["job_id"],),
                ).fetchone()
                is not None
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
        reference = (
            integrations.import_job(job)
            if delivery["channel"] == "jobops"
            else integrations.notify(job)
        )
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
    except integrations.RetryableError:
        with transaction(db):
            fail(db, task, clock(), "Falha temporária")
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
        if delivery["channel"] == "jobops" and not _open_reviews(
            db, delivery["job_id"]
        ):
            schedule(db, delivery["job_id"], now)


def _uncertain(db, task, now):
    result = db.execute(
        "UPDATE tasks SET state='uncertain',owner=NULL,lease_until=NULL,updated_at=? WHERE id=? AND owner=? AND attempts=? AND state='sending' AND lease_until>?",
        (now, task["id"], task["owner"], task["attempts"], now),
    )
    if result.rowcount != 1:
        raise ValueError("Reserva expirada")


def reconcile_delivery(db, delivery_id, now, reference, author, reason):
    """Resolve uncertain delivery with remote ID or documented proven absence."""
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
            "SELECT * FROM deliveries WHERE id=?", (delivery_id,)
        ).fetchone()
        if delivery is None or delivery["state"] not in ("uncertain", "sending"):
            raise ValueError("Entrega não está incerta")
        task = db.execute(
            "SELECT id FROM tasks WHERE stage='deliver' AND key=? AND state='uncertain'",
            (str(delivery_id),),
        ).fetchone()
        if task is None:
            raise ValueError("Reserva ainda não está incerta")
        reconcile(db, task["id"], now, confirmed=reference is not None)
        db.execute(
            "UPDATE deliveries SET state=?,remote_reference=?,reason=? WHERE id=?",
            ("confirmed" if reference else "pending", reference, reason, delivery_id),
        )
        db.execute(
            "INSERT INTO reviews(job_id,reason,author,action,acted_at) VALUES(?,?,?,'reconcile',?)",
            (delivery["job_id"], reason, author, now),
        )
        if (
            reference
            and delivery["channel"] == "jobops"
            and not _open_reviews(db, delivery["job_id"])
        ):
            schedule(db, delivery["job_id"], now)
