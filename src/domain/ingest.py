"""Import public, normalized opportunities and alert about new collected ones.

Offline imports only store and score openings. Openings collected from a portal
(origin "firecrawl") are queued for an alert when a profile asks for it.
"""

import hashlib
import json
from datetime import datetime

from domain.config import active_profiles, profile_version
from domain.decision import (
    _deadline,
    _norm,
    decision_for_score,
    is_open,
    job_identity,
    score_profile,
)
from integrations.delivery import _open_reviews, schedule
from storage import job_by_identity, transaction

DECISIONS = ("archive", "review", "keep", "notify")
UNRELATED = "cargo sem relação com o perfil"
MISSING = "vaga ausente da listagem"
METADATA = {
    "ingest_origin",
    "history",
    "first_seen_at",
    "last_seen_at",
    "updated_at",
    "deadline_changed",
    "decision",
    "reason",
    "missing_since",
    "last_missing_at",
    "score",
    "identity_key",
    "profile_versions",
    "manual_eligible",
    "approved_terms",
}


def matches_profile(item: dict, profile: dict) -> bool:
    text = _norm(item["role"] + " " + (item.get("specialty") or ""))
    terms = profile.get("keywords", []) + profile.get("priority_keywords", [])
    return any(_norm(term) in text for term in terms if term) and not any(
        _norm(term) in text for term in profile.get("excluded_terms", []) if term
    )


def open_urls(db, source_id: str, now: float) -> list[str]:
    """Collected openings worth revisiting, least recently checked first."""
    found = []
    for row in db.execute(
        """SELECT data FROM jobs WHERE CASE WHEN json_valid(data) THEN
            json_extract(data,'$.source_id')=?
            AND json_extract(data,'$.ingest_origin')='firecrawl' END
            AND id NOT IN (SELECT job_id FROM reviews
                WHERE action='archive' AND job_id IS NOT NULL)""",
        (source_id,),
    ):
        job = json.loads(row["data"])
        if (
            job.get("decision") == "archive"
            or job.get("registration_open") is False
            or (job.get("deadline") and not is_open({"deadline": job["deadline"]}, now))
        ):
            continue
        checked = job.get("last_missing_at") or job["last_seen_at"]
        found.append((datetime.fromisoformat(checked), job["source_url"]))
    return [url for _, url in sorted(found)]


def _assess(item, profiles):
    """Return the best (decision, score, reason) and the fields stored with it."""
    matching = [p for p in profiles if matches_profile(item, p)]
    results = []
    for profile in matching:
        score, reason = score_profile(item, profile)
        results.append((decision_for_score(score, profile), score, reason))
    best = max(
        results,
        key=lambda r: (DECISIONS.index(r[0]), r[1]),
        default=("archive", 0, UNRELATED),
    )
    return best, {
        "profiles": [p["id"] for p in matching],
        "profile_versions": {p["id"]: profile_version(p) for p in profiles},
        "score": best[1],
    }


def _operator_actions(db, job_id):
    return {
        row["action"]
        for row in db.execute(
            "SELECT action FROM reviews WHERE job_id=? AND action IN ('approve','archive')",
            (job_id,),
        )
    }


def _approved_terms(job):
    """Return the [deadline, conflict] the operator saw when approving the job."""
    if job.get("decision") == "review" and "approved_terms" in job:
        return job["approved_terms"]
    return [job.get("deadline"), bool(job.get("deadline_conflict"))]


def _review_approved(item, terms, closed):
    """Return why an approved job needs the operator again, or None."""
    deadline, conflict = terms
    if closed:
        return None
    if item.get("deadline_conflict"):
        return None if conflict else "prazo divergente"
    if deadline and item.get("deadline") != deadline:
        return "prazo alterado" if item.get("deadline") else "prazo ausente"
    return None


def _sync_review(db, job_id, reason, now):
    """Keep a single open review for the current cause and close resolved ones."""
    db.execute(
        """UPDATE reviews SET action='reprocessed',author='job-searcher',acted_at=?,
        resolution='Causa resolvida em nova coleta'
        WHERE job_id=? AND action IS NULL AND evidence_id IS NULL AND reason IS NOT ?""",
        (now, job_id, reason),
    )
    if (
        reason is not None
        and not db.execute(
            "SELECT 1 FROM reviews WHERE job_id=? AND action IS NULL AND reason=?",
            (job_id, reason),
        ).fetchone()
    ):
        db.execute("INSERT INTO reviews(job_id,reason) VALUES(?,?)", (job_id, reason))


def ingest(
    db,
    items: list[dict],
    profiles: list[dict],
    *,
    all_roles: bool = False,
    origin: str = "offline",
    listed_urls: list[str] | None = None,
    rejected_urls: list[str] | None = None,
    collected_at: str | None = None,
) -> dict[str, int]:
    if origin not in ("offline", "firecrawl"):
        raise ValueError("unsupported ingest origin")
    counts = dict.fromkeys(("inserted", "updated", "unchanged", "skipped"), 0)
    with transaction(db):
        for item in items:
            source = item["source_id"]
            timestamp = datetime.fromisoformat(item["collected_at"])
            if timestamp.tzinfo is None:
                raise ValueError("collected_at requires timezone")
            now = timestamp.timestamp()
            _deadline(item.get("deadline"))
            if (
                source not in ("gupy", "sesc_rs", "prefeitura_poa")
                or item.get("publication_type") != "abertura"
            ):
                raise ValueError("unsupported source or publication")
            if not all(
                isinstance(item.get(k), str) and item[k].strip()
                for k in ("role", "employer", "city", "state", "source_url")
            ):
                raise ValueError("missing required field")
            if source == "prefeitura_poa":
                if not item.get("notice_id"):
                    raise ValueError("notice_id required")
                identity = job_identity(item)
                row = job_by_identity(db, identity, job_identity)
            else:
                if not item.get("external_id"):
                    raise ValueError("external_id required")
                identity = hashlib.sha256(
                    json.dumps(
                        [source, item["external_id"]],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode()
                ).hexdigest()
                row = db.execute(
                    "SELECT id,data FROM jobs WHERE identity_key=?", (identity,)
                ).fetchone()
            (decision, score, reason), assessment = _assess(
                item, active_profiles(profiles, source)
            )
            matching = assessment["profiles"]
            if not matching and not all_roles and row is None:
                counts["skipped"] += 1
                continue
            old = json.loads(row["data"]) if row else None
            actions = _operator_actions(db, row["id"]) if row else set()
            if old and (
                old.get("ingest_origin") not in ("offline", "firecrawl")
                or "archive" in actions
            ):
                counts["skipped"] += 1
                continue
            previous = (
                {k: v for k, v in old.items() if k not in METADATA} if old else None
            )
            content = {k: v for k, v in item.items() if k != "collected_at"}
            prior_content = {
                k: v
                for k, v in (previous or {}).items()
                if k not in ("collected_at", "profiles")
            }
            profile_changed = bool(old and old.get("profiles", []) != matching)
            same = False
            if old:
                last = datetime.fromisoformat(old["last_seen_at"])
                missing_since = old.get("last_missing_at") or old.get("missing_since")
                if timestamp < last or (
                    missing_since and timestamp <= datetime.fromisoformat(missing_since)
                ):
                    counts["unchanged"] += 1
                    continue
                same = timestamp == last
                if same and content != prior_content:
                    raise ValueError("different data for the same collection timestamp")
            # The same snapshot can only be reassessed, it confirms nothing new.
            include = all_roles or (
                same and not profile_changed and old.get("decision") != "archive"
            )
            deadline = item.get("deadline")
            conflict = item.get("deadline_conflict")
            if same:
                deadline_changed = bool(old.get("deadline_changed"))
            else:
                deadline_changed = bool(
                    old
                    and previous.get("deadline")
                    and deadline
                    and previous["deadline"] != deadline
                ) or bool(old and old.get("deadline_changed") and conflict)
            closed = item.get("registration_open") is False or bool(
                deadline and not is_open({"deadline": deadline}, now)
            )
            if closed and not conflict:
                deadline_changed = False
            terms = _approved_terms(old) if "approve" in actions else None
            if terms:
                reason = _review_approved(item, terms, closed)
                decision = "review" if reason else "keep"
                reason = reason or "Aprovada pelo operador"
            elif not matching and not include and not closed:
                pass
            elif conflict:
                decision, reason = "review", "prazo divergente"
            elif deadline_changed:
                decision, reason = "review", "prazo alterado"
            elif closed:
                if not matching or decision != "archive":
                    decision, reason = "keep", "inscrições encerradas"
            elif not deadline:
                decision, reason = "review", "prazo ausente"
            elif not matching:
                decision, reason = "keep", None
            elif all_roles and decision == "archive":
                decision = "keep"
            edited = (
                bool(old) and not same and (content != prior_content or profile_changed)
            )
            resolved = (
                bool(old)
                and not same
                and bool(
                    old.get("missing_since")
                    or (old.get("decision") == "review" and decision != "review")
                )
            )
            changed = edited or resolved
            history = list(old.get("history", [])) if old else []
            if edited:
                history.append(dict(previous, ingest_origin=old["ingest_origin"]))
            data = dict(
                item,
                **assessment,
                identity_key=identity,
                ingest_origin=old["ingest_origin"] if same else origin,
                history=history,
                first_seen_at=old["first_seen_at"] if old else item["collected_at"],
                last_seen_at=item["collected_at"],
                updated_at=old["updated_at"]
                if old and not changed
                else item["collected_at"],
                deadline_changed=deadline_changed,
                decision=decision,
                manual_eligible=decision == "review" and score > 0,
            )
            if reason is not None:
                data["reason"] = reason
            if terms and decision == "review":
                data["approved_terms"] = terms
            payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
            if row:
                job_id = row["id"]
                db.execute("UPDATE jobs SET data=? WHERE id=?", (payload, job_id))
                counts["updated" if changed else "unchanged"] += 1
            else:
                job_id = db.execute(
                    "INSERT INTO jobs(identity_key,data) VALUES(?,?)",
                    (identity, payload),
                ).lastrowid
                counts["inserted"] += 1
            _sync_review(db, job_id, reason if decision == "review" else None, now)
            if (
                origin == "firecrawl"
                and decision == "notify"
                and not _open_reviews(db, job_id)
            ):
                schedule(db, job_id, now)
        if origin == "firecrawl" and collected_at:
            _mark_missing(
                db, profiles, listed_urls, rejected_urls, collected_at, counts
            )
    return counts


def _mark_missing(db, profiles, listed_urls, rejected_urls, collected_at, counts):
    collected_at_time = datetime.fromisoformat(collected_at)
    now = collected_at_time.timestamp()
    probes = []
    if listed_urls is not None:
        probes.append(("sesc_rs", set(listed_urls), False))
    if rejected_urls:
        probes.append(("gupy", set(rejected_urls), True))
    for source, present, rejected in probes:
        rows = db.execute(
            """SELECT id,identity_key,data FROM jobs
            WHERE CASE WHEN json_valid(data) THEN
                json_extract(data,'$.source_id')=?
                AND json_extract(data,'$.ingest_origin')='firecrawl'
            END""",
            (source,),
        ).fetchall()
        for row in rows:
            data = json.loads(row["data"])
            last_missing_at = data.get("last_missing_at") or data.get("missing_since")
            actions = _operator_actions(db, row["id"])
            if (
                (data.get("source_url") in present) != rejected
                or data.get("registration_open") is False
                or data.get("decision") == "archive"
                or (
                    data.get("deadline")
                    and not is_open({"deadline": data["deadline"]}, now)
                )
                or "archive" in actions
                or datetime.fromisoformat(data["last_seen_at"]) >= collected_at_time
                or (
                    last_missing_at
                    and datetime.fromisoformat(last_missing_at) >= collected_at_time
                )
            ):
                continue
            # An approval given while the job was missing already covers this cause.
            if not (data.get("missing_since") and "approve" in actions):
                (_, score, _), assessment = _assess(
                    data, active_profiles(profiles, source)
                )
                if "approve" in actions:
                    data["approved_terms"] = _approved_terms(data)
                data.update(
                    assessment,
                    identity_key=row["identity_key"],
                    decision="review",
                    reason=MISSING,
                    manual_eligible=score > 0,
                )
            data.setdefault("missing_since", collected_at)
            data["last_missing_at"] = collected_at
            db.execute(
                "UPDATE jobs SET data=? WHERE id=?",
                (json.dumps(data, ensure_ascii=False, sort_keys=True), row["id"]),
            )
            if data["decision"] == "review":
                _sync_review(db, row["id"], data["reason"], now)
            counts["updated"] += 1
