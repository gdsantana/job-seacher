"""Local, read-only dashboard API."""

import json
import sqlite3
import time
from contextlib import closing
from datetime import datetime
from pathlib import Path
from wsgiref.simple_server import WSGIRequestHandler, make_server

from domain.dashboard import list_sources, project_jobs
from domain.decision import TZ

FIELDS = (
    "id",
    "role",
    "employer",
    "city",
    "state",
    "source",
    "source_url",
    "status",
    "deadline",
    "salary_brl",
    "modality",
    "contract",
    "note",
)


# Wait for the collector's commit, but answer before the 2 s healthcheck timeout.
DB_TIMEOUT = 1.5


def application(db_path, sources):
    def app(environ, start_response):
        if environ.get("PATH_INFO") != "/api/v1/jobs":
            status, body = "404 Not Found", {"error": "not_found"}
        elif environ.get("REQUEST_METHOD") != "GET":
            status, body = "405 Method Not Allowed", {"error": "method_not_allowed"}
        else:
            try:
                now = time.time()
                uri = Path(db_path).resolve().as_uri() + "?mode=ro"
                with closing(sqlite3.connect(uri, uri=True, timeout=DB_TIMEOUT)) as db:
                    db.row_factory = sqlite3.Row
                    db.execute("BEGIN")
                    jobs, hidden = project_jobs(db, sources, now)
                    body = {
                        "as_of": datetime.fromtimestamp(now, TZ).isoformat(),
                        "jobs": [
                            {field: job[field] for field in FIELDS} for job in jobs
                        ],
                        "hidden": hidden,
                        "sources": list_sources(db, sources, now),
                    }
                status = "200 OK"
            except (sqlite3.Error, OSError):
                status, body = (
                    "503 Service Unavailable",
                    {"error": "database_unavailable"},
                )
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(data))),
            ("Cache-Control", "no-store"),
        ]
        if status.startswith("405"):
            headers.append(("Allow", "GET"))
        start_response(status, headers)
        return [data]

    return app


class QuietHandler(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def serve(db_path, sources, port, host="127.0.0.1"):
    with make_server(
        host, port, application(db_path, sources), handler_class=QuietHandler
    ) as server:
        server.serve_forever()
