"""Command line entry point for the collector."""

import argparse
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from urllib3.exceptions import HTTPError

from discovery import ADAPTERS, DiscoveryError
from domain.config import load_config
from integrations import RetryableError
from storage import connect, is_alive, reopen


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
    for name in ("test", "run"):
        sources.add_parser(name).add_argument("source")
    profiles = commands.add_parser("profiles").add_subparsers(
        dest="action", required=True
    )
    profiles.add_parser("reprocess").add_argument("profile")
    reviews = commands.add_parser("review").add_subparsers(dest="action", required=True)
    reviews.add_parser("list")
    for name in ("approve", "archive"):
        command = reviews.add_parser(name)
        command.add_argument("id", type=int)
        command.add_argument("--author", required=True)
        command.add_argument("--reason", required=True)
    deliveries = commands.add_parser("deliveries").add_subparsers(
        dest="action", required=True
    )
    reconcile = deliveries.add_parser("reconcile")
    reconcile.add_argument("id", type=int)
    reconcile.add_argument("--author", required=True)
    reconcile.add_argument("--reason", required=True)
    choice = reconcile.add_mutually_exclusive_group(required=True)
    choice.add_argument("--reference")
    choice.add_argument("--absent", action="store_true")
    tasks = commands.add_parser("tasks").add_subparsers(dest="action", required=True)
    retry = tasks.add_parser(
        "retry", help="Devolve à fila tarefas em revisão, exceto entregas"
    )
    choice = retry.add_mutually_exclusive_group(required=True)
    choice.add_argument("id", type=int, nargs="?")
    choice.add_argument("--all", action="store_true")
    commands.add_parser("health", help="Verifica se o coletor progrediu recentemente")
    commands.add_parser("serve")
    api = commands.add_parser("api")
    api.add_argument("--port", type=int, default=8000)
    api.add_argument("--host", default="127.0.0.1")
    ingest = commands.add_parser(
        "ingest",
        help="Importa relatórios JSON locais",
        description="Importa relatórios JSON locais sem acessar a rede.",
    )
    ingest.add_argument(
        "--file",
        type=Path,
        action="append",
        required=True,
        help="Arquivo JSON; pode ser repetido",
    )
    ingest.add_argument(
        "--dry-run", action="store_true", help="Simula sem alterar o banco"
    )
    ingest.add_argument(
        "--all-roles", action="store_true", help="Inclui cargos fora dos perfis ativos"
    )
    recommend = commands.add_parser("recommend", help="Recomenda vagas para um perfil")
    recommend.add_argument("--profile", required=True)
    recommend.add_argument("--queue-discord", action="store_true")
    commands.add_parser("init-db")
    commands.add_parser("status")
    return app


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "init-db":
            args.db.parent.mkdir(parents=True, exist_ok=True)
            with closing(connect(args.db)):
                pass
            return 0
        if args.command == "health":
            # Reads only file times: no configuration, database or migration.
            if is_alive(args.db, time.time()):
                print("Coletor ativo.")
                return 0
            print("Coletor sem progresso recente.", file=sys.stderr)
            return 1
        sources, profiles = load_config(args.config, ADAPTERS)
        if args.command == "recommend":
            from cli.recommend import run

            return run(
                args.db,
                sources,
                profiles,
                args.profile,
                queue_discord=args.queue_discord,
            )
        if args.command == "ingest":
            from cli.ingest import run

            return run(args, sources, profiles)
        if args.command == "api":
            from cli.api import serve

            serve(args.db, sources, args.port, args.host)
            return 0
        if args.command == "config":
            print(
                f"Configuração válida. Fontes: {len(sources)}. Perfis: {len(profiles)}."
            )
            return 0
        if args.command == "sources" and args.action in ("test", "run"):
            source = next((s for s in sources if s["id"] == args.source), None)
            if not source or not source.get("adapter"):
                print("Fonte desconhecida ou sem configuração.", file=sys.stderr)
                return 1
            if args.action == "test" and source.get("structured"):
                from discovery.structured import collect
                from domain.normalize import normalize

                print(f"{len(normalize(collect(source, profiles), [source]))} vagas")
                return 0
            if args.action == "test":
                batch = ADAPTERS[source["adapter"]](source).discover(source, None)
                print(f"{len(batch['references'])} referências")
                for ref in batch["references"][:5]:
                    url = urlsplit(ref["url"])
                    print(
                        urlunsplit((url.scheme, url.hostname or "", url.path, "", "")),
                        len(ref["attachments"]),
                        "anexos",
                    )
                return 0
            if not source.get("enabled"):
                print("Fonte desativada.", file=sys.stderr)
                return 1
        if args.command == "profiles":
            profile = next((p for p in profiles if p["id"] == args.profile), None)
            if not profile or not profile.get("enabled"):
                print("Perfil desconhecido ou desativado.", file=sys.stderr)
                return 1
        args.db.parent.mkdir(parents=True, exist_ok=True)
        if args.command == "serve":
            from cli.worker import serve

            serve(args.db, sources, profiles)
            return 0
        with closing(connect(args.db)) as db:
            if args.command == "status":
                from storage import recover_expired

                recover_expired(db, time.time())
                for stage, state, total in db.execute(
                    "SELECT stage,state,count(*) FROM tasks WHERE stage!='deliver' OR key IN (SELECT CAST(id AS TEXT) FROM deliveries WHERE channel='discord') GROUP BY stage,state ORDER BY stage,state"
                ):
                    print("tasks", stage, state, total)
                for channel, state, total in db.execute(
                    "SELECT channel,state,count(*) FROM deliveries WHERE channel='discord' GROUP BY channel,state ORDER BY channel,state"
                ):
                    print("deliveries", channel, state, total)
                print(
                    "reviews",
                    db.execute(
                        "SELECT count(*) FROM reviews WHERE action IS NULL"
                    ).fetchone()[0],
                )
            elif args.command == "sources" and args.action == "list":
                for source in sources:
                    row = db.execute(
                        "SELECT datetime(last_success,'unixepoch'),last_error FROM sources WHERE id=?",
                        (source["id"],),
                    ).fetchone()
                    print(
                        source["id"],
                        "ativa" if source["enabled"] else "desativada",
                        f"{source['interval_minutes']}min",
                        "sucesso UTC",
                        row[0] if row else "-",
                        "erro",
                        (row[1] if row else None) or "-",
                    )
            elif args.command == "sources":
                from cli.worker import run_once

                return 1 if run_once(db, [source], profiles, time.time) else 0
            elif args.command == "profiles":
                from cli.worker import drain
                from domain.analysis import reprocess

                reprocess(
                    db,
                    profile,
                    {
                        s["id"]
                        for s in sources
                        if s.get("enabled") and not s.get("structured")
                    },
                    time.time(),
                )
                drain(
                    db,
                    [s for s in sources if not s.get("structured")],
                    profiles,
                    time.time,
                    stages=["analyze", "deliver"],
                )
            elif args.command == "review":
                from cli.review import list_pending, resolve

                if args.action == "list":
                    for item in list_pending(db):
                        print(json.dumps(item, ensure_ascii=False))
                else:
                    resolve(
                        db, args.id, args.action, args.author, args.reason, time.time()
                    )
            elif args.command == "tasks":
                total = reopen(db, time.time(), args.id)
                if not total and not args.all:
                    print(
                        "Tarefa inexistente, fora de revisão ou de entrega.",
                        file=sys.stderr,
                    )
                    return 1
                print(f"{total} tarefa(s) devolvida(s) à fila.")
            elif args.command == "deliveries":
                from integrations.delivery import reconcile_delivery

                reconcile_delivery(
                    db, args.id, time.time(), args.reference, args.author, args.reason
                )
        return 0
    except KeyboardInterrupt:
        print("Operação interrompida.", file=sys.stderr)
        return 130
    except (
        sqlite3.Error,
        DiscoveryError,
        HTTPError,
        OSError,
        ValueError,
        RetryableError,
    ) as exc:
        print(
            f"Operação falhou ({type(exc).__name__}). Verifique a configuração e as pendências.",
            file=sys.stderr,
        )
        return 1
