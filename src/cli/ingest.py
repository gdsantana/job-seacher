"""Offline import of JSON reports."""

import json
import sqlite3
import sys
from contextlib import closing

from domain.ingest import ingest
from domain.normalize import normalize
from storage import connect, migrate


def run(args, sources, profiles):
    items = []
    for position, path in enumerate(args.file, 1):
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            print(
                f"Não foi possível ler o arquivo {position} do lote.", file=sys.stderr
            )
            return 1
        try:
            items.extend(normalize(json.loads(content), sources, strict=True))
        except ValueError:
            print(
                f"JSON inválido ou formato não reconhecido no arquivo {position} do lote.",
                file=sys.stderr,
            )
            return 1

    if not args.dry_run:
        args.db.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(":memory:" if args.dry_run else args.db)) as db:
        if args.dry_run and args.db.exists():
            with closing(
                sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
            ) as source:
                source.backup(db)
            migrate(db)
        try:
            result = ingest(db, items, profiles, all_roles=args.all_roles)
        except ValueError:
            print("Conflito ou dados inválidos na importação.", file=sys.stderr)
            return 1
    print(json.dumps({**result, "dry_run": args.dry_run}, ensure_ascii=False))
    return 0
