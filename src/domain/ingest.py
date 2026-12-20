"""Import public, normalized opportunities without scheduling pipeline work."""

import hashlib
import json
from datetime import datetime

from domain.config import active_profiles
from domain.decision import _deadline, _norm, is_open, job_identity
from storage import transaction


def matches_profile(item: dict, profile: dict) -> bool:
    text = _norm(item["role"] + " " + (item.get("specialty") or ""))
    terms = profile.get("keywords", []) + profile.get("priority_keywords", [])
    return any(_norm(term) in text for term in terms if term) and not any(
        _norm(term) in text for term in profile.get("excluded_terms", []) if term
    )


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
            matching = [
                profile["id"]
                for profile in active_profiles(profiles, source)
                if matches_profile(item, profile)
            ]
            if not matching and not all_roles and row is None:
                counts["skipped"] += 1
                continue
            old = json.loads(row["data"]) if row else None
            if old and (
                old.get("ingest_origin") not in ("offline", "firecrawl")
                or db.execute(
                    "SELECT 1 FROM reviews WHERE job_id=? AND action IN ('approve','archive') LIMIT 1",
                    (row["id"],),
                ).fetchone()
            ):
                counts["skipped"] += 1
                continue
            metadata = {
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
            }
            previous = (
                {k: v for k, v in old.items() if k not in metadata} if old else None
            )
            current = dict(item, profiles=matching)
            content = {
                k: v
                for k, v in current.items()
                if k not in ("collected_at", "profiles")
            }
            prior_content = {
                k: v
                for k, v in (previous or {}).items()
                if k not in ("collected_at", "profiles")
            }
            profile_changed = bool(old and old.get("profiles", []) != matching)
            changed = content != prior_content or profile_changed
            if old:
                last = datetime.fromisoformat(old["last_seen_at"])
                missing_since = old.get("last_missing_at") or old.get("missing_since")
                if timestamp < last or (
                    missing_since and timestamp <= datetime.fromisoformat(missing_since)
                ):
                    counts["unchanged"] += 1
                    continue
                if timestamp == last:
                    if content != prior_content:
                        raise ValueError(
                            "different data for the same collection timestamp"
                        )
                    if profile_changed or (
                        all_roles and old.get("decision") == "archive"
                    ):
                        old["profiles"] = matching
                        if old.get("decision") != "review":
                            old["decision"] = (
                                "archive" if not matching and not all_roles else "keep"
                            )
                            old.pop("reason", None)
                            if old["decision"] == "archive":
                                old["reason"] = "cargo sem relação com o perfil"
                        db.execute(
                            "UPDATE jobs SET data=? WHERE id=?",
                            (
                                json.dumps(old, ensure_ascii=False, sort_keys=True),
                                row["id"],
                            ),
                        )
                    counts["unchanged"] += 1
                    continue
            history = list(old.get("history", [])) if old else []
            if old and changed:
                history.append(dict(previous, ingest_origin=old["ingest_origin"]))
            deadline = item.get("deadline")
            conflict = item.get("deadline_conflict")
            deadline_changed = bool(
                old
                and previous.get("deadline")
                and deadline
                and previous["deadline"] != deadline
            ) or bool(old and old.get("deadline_changed") and conflict)
            closed = item.get("registration_open") is False or bool(
                deadline and not is_open({"deadline": deadline}, timestamp.timestamp())
            )
            if closed and not conflict:
                deadline_changed = False
            review = bool(
                conflict or (not closed and (deadline_changed or not deadline))
            )
            resolved = bool(
                old
                and (
                    old.get("missing_since")
                    or (old.get("decision") == "review" and not review)
                )
            )
            changed = changed or resolved
            data = dict(
                item,
                profiles=matching,
                ingest_origin=origin,
                history=history,
                first_seen_at=old["first_seen_at"] if old else item["collected_at"],
                last_seen_at=item["collected_at"],
                updated_at=item["collected_at"] if changed else old["updated_at"],
                deadline_changed=deadline_changed,
                decision=(
                    "archive"
                    if not matching and not all_roles and not closed
                    else "review"
                    if review
                    else "keep"
                ),
            )
            reason = (
                "cargo sem relação com o perfil"
                if not matching and not all_roles and not closed
                else item.get("reason")
            )
            if reason is not None:
                data["reason"] = reason
            payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
            if row:
                db.execute("UPDATE jobs SET data=? WHERE id=?", (payload, row["id"]))
                counts["updated" if changed else "unchanged"] += 1
            else:
                db.execute(
                    "INSERT INTO jobs(identity_key,data) VALUES(?,?)",
                    (identity, payload),
                )
                counts["inserted"] += 1
        if origin == "firecrawl" and collected_at:
            collected_at_time = datetime.fromisoformat(collected_at)
            probes = []
            if listed_urls is not None:
                probes.append(("sesc_rs", set(listed_urls), False))
            if rejected_urls:
                probes.append(("gupy", set(rejected_urls), True))
            for source, present, rejected in probes:
                rows = db.execute(
                    """SELECT id,data FROM jobs
                    WHERE CASE WHEN json_valid(data) THEN
                        json_extract(data,'$.source_id')=?
                        AND json_extract(data,'$.ingest_origin')='firecrawl'
                    END""",
                    (source,),
                ).fetchall()
                for row in rows:
                    data = json.loads(row["data"])
                    last_missing_at = data.get("last_missing_at") or data.get(
                        "missing_since"
                    )
                    if (
                        (data.get("source_url") in present) != rejected
                        or data.get("registration_open") is False
                        or data.get("decision") == "archive"
                        or (
                            data.get("deadline")
                            and not is_open(
                                {"deadline": data["deadline"]},
                                collected_at_time.timestamp(),
                            )
                        )
                        or db.execute(
                            "SELECT 1 FROM reviews WHERE job_id=? AND action IN ('approve','archive') LIMIT 1",
                            (row["id"],),
                        ).fetchone()
                        or datetime.fromisoformat(data["last_seen_at"])
                        >= collected_at_time
                        or (
                            last_missing_at
                            and datetime.fromisoformat(last_missing_at)
                            >= collected_at_time
                        )
                    ):
                        continue
                    data["decision"] = "review"
                    data.setdefault("missing_since", collected_at)
                    data["last_missing_at"] = collected_at
                    data["reason"] = "vaga ausente da listagem"
                    db.execute(
                        "UPDATE jobs SET data=? WHERE id=?",
                        (
                            json.dumps(data, ensure_ascii=False, sort_keys=True),
                            row["id"],
                        ),
                    )
                    counts["updated"] += 1
    return counts
