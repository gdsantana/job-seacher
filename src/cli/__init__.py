"""Command line entry point for the collector."""

import argparse
from contextlib import closing
from pathlib import Path

from discovery import ADAPTERS, DiscoveryError
from domain.config import load_config
from storage import connect


def parser():
    app = argparse.ArgumentParser(prog="job-searcher")
    app.add_argument("--config", type=Path, default=Path("config"))
    app.add_argument("--db", type=Path, default=Path("data/jobs.sqlite"))
    commands = app.add_subparsers(dest="command", required=True)
    commands.add_parser("config").add_argument("action", choices=["validate"])
    sources = commands.add_parser("sources").add_subparsers(
        dest="action", required=True
    )
    sources.add_parser("list")
    sources.add_parser("test").add_argument("source")
    return app


def main(argv=None):
    app = parser()
    args = app.parse_args(argv)
    try:
        sources, profiles = load_config(args.config, ADAPTERS)
        if args.command == "config":
            print(
                f"Configuração válida. Fontes: {len(sources)}. Perfis: {len(profiles)}."
            )
            return 0
        if args.action == "test":
            source = next((s for s in sources if s["id"] == args.source), None)
            if not source or not source.get("adapter"):
                raise ValueError(
                    "Fonte desconhecida ou ainda sem configuração de acesso."
                )
            batch = ADAPTERS[source["adapter"]](source).discover(source, None)
            print(f"{len(batch['references'])} referências")
            for ref in batch["references"][:5]:
                print(ref["url"].split("?")[0], len(ref["attachments"]), "anexos")
            return 0
        args.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(args.db)) as db:
            for source in sources:
                row = db.execute(
                    "SELECT datetime(last_success,'unixepoch'),last_error FROM sources WHERE id=?",
                    (source["id"],),
                ).fetchone()
                status = "ativa" if source["enabled"] else "desativada"
                print(
                    source["id"],
                    status,
                    f"{source['interval_minutes']}min",
                    "sucesso UTC",
                    row[0] if row else "-",
                    "erro",
                    row[1] if row else "-",
                )
    except (ValueError, DiscoveryError) as exc:
        app.error(str(exc))
    return 0
