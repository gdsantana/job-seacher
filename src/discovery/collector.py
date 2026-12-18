"""Persist discovery and fetch results with their next task atomically."""

import hashlib
import json

from discovery import ADAPTERS, DiscoveryError
from storage import complete, enqueue, transaction


def discover(db, source: dict, now: float) -> int:
    source_id = source["id"]
    row = db.execute(
        "SELECT checkpoint FROM sources WHERE id=?", (source_id,)
    ).fetchone()
    checkpoint = json.loads(row["checkpoint"]) if row and row["checkpoint"] else None
    result = ADAPTERS[source["adapter"]](source).discover(source, checkpoint)
    with transaction(db):
        db.execute(
            "INSERT INTO sources(id) VALUES (?) ON CONFLICT(id) DO NOTHING",
            (source_id,),
        )
        # A 304 keeps the last listing membership; attachments remain independently tracked.
        if result["unchanged"]:
            current_ids = (checkpoint or {}).get("_document_ids")
            if current_ids is None:
                current_ids = [
                    row["id"]
                    for row in db.execute(
                        "SELECT id FROM documents WHERE source_id=?", (source_id,)
                    )
                ]
        else:
            current_ids = []
            for reference in result["references"]:
                url = reference["url"]
                attachments = reference.get("attachments", [])
                db.execute(
                    "INSERT INTO documents(source_id,canonical_url,origin_url,links) VALUES(?,?,?,?) ON CONFLICT(source_id,canonical_url) DO UPDATE SET origin_url=excluded.origin_url, links=excluded.links",
                    (
                        source_id,
                        url,
                        reference.get("origin_url"),
                        json.dumps(attachments),
                    ),
                )
                current_ids.append(
                    db.execute(
                        "SELECT id FROM documents WHERE source_id=? AND canonical_url=?",
                        (source_id, url),
                    ).fetchone()["id"]
                )
                for attachment in attachments:
                    db.execute(
                        "INSERT INTO documents(source_id,canonical_url,origin_url) VALUES(?,?,?) ON CONFLICT(source_id,canonical_url) DO NOTHING",
                        (source_id, attachment, url),
                    )

        ids = set(current_ids)
        ids.update(
            row["id"]
            for row in db.execute(
                """SELECT child.id FROM documents child JOIN documents parent
               ON child.source_id=parent.source_id AND child.origin_url=parent.canonical_url
               WHERE child.source_id=?""",
                (source_id,),
            )
        )
        rows = [{"id": document_id} for document_id in ids]
        next_checkpoint = dict(result["checkpoint"] or {})
        next_checkpoint["_document_ids"] = current_ids
        for row in rows:
            enqueue(
                db,
                "fetch",
                str(row["id"]),
                {"source_id": source_id, "document_id": row["id"]},
                now,
            )
        db.execute(
            "UPDATE sources SET checkpoint=?,last_success=?,last_attempt=?,last_error=NULL WHERE id=?",
            (json.dumps(next_checkpoint), now, now, source_id),
        )
        return len(rows)


def fetch(db, task, source: dict, clock) -> None:
    payload = json.loads(task["payload"])
    if task["stage"] != "fetch" or payload["source_id"] != source["id"]:
        raise ValueError("Invalid fetch task")
    document = db.execute(
        "SELECT * FROM documents WHERE id=? AND source_id=?",
        (payload["document_id"], source["id"]),
    ).fetchone()
    if document is None:
        raise ValueError("Document not found")
    result = ADAPTERS[source["adapter"]](source).fetch(
        {
            "url": document["canonical_url"],
            "etag": document["etag"],
            "last_modified": document["last_modified"],
        }
    )
    now = clock()
    with transaction(db):
        if result["unchanged"]:
            version = db.execute(
                "SELECT * FROM versions WHERE id=? AND document_id=?",
                (document["current_version_id"], document["id"]),
            ).fetchone()
            if version is None or (
                version["extracted_at"] is None and version["content"] is None
            ):
                raise DiscoveryError("304 sem versão local íntegra")
        else:
            content = result["content"]
            digest = hashlib.sha256(content).hexdigest()
            db.execute(
                "INSERT INTO versions(document_id,sha256,content,content_type) VALUES(?,?,?,?) ON CONFLICT(document_id,sha256) DO NOTHING",
                (document["id"], digest, content, result["content_type"]),
            )
            version = db.execute(
                "SELECT * FROM versions WHERE document_id=? AND sha256=?",
                (document["id"], digest),
            ).fetchone()
            if version["extracted_at"] is None and version["content"] is None:
                db.execute(
                    "UPDATE versions SET content=?,content_type=? WHERE id=?",
                    (content, result["content_type"], version["id"]),
                )
        db.execute(
            "UPDATE documents SET current_version_id=?,last_checked=?,http_status=?,etag=?,last_modified=? WHERE id=?",
            (
                version["id"],
                now,
                304 if result["unchanged"] else 200,
                result.get("etag") or document["etag"]
                if result["unchanged"]
                else result.get("etag"),
                result.get("last_modified") or document["last_modified"]
                if result["unchanged"]
                else result.get("last_modified"),
                document["id"],
            ),
        )
        if version["extracted_at"] is None:
            enqueue(
                db,
                "extract",
                str(version["id"]),
                {"source_id": source["id"], "version_id": version["id"]},
                now,
            )
        elif version["id"] != document["current_version_id"]:
            enqueue(
                db,
                "analyze",
                str(version["id"]),
                {"source_id": source["id"], "version_id": version["id"]},
                now,
            )
        complete(db, task, now)
