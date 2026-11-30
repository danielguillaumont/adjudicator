"""Command-line interface: ``adjudicator`` (alias ``adj``)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from adjudicator import __version__
from adjudicator.branding import CLI_NAME, PRODUCT_NAME, PRODUCT_TAGLINE
from adjudicator.config import get_settings

API_DIR = Path(__file__).resolve().parents[1]

Handler = Callable[[argparse.Namespace], int]


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"{PRODUCT_NAME} {__version__}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run("adjudicator.main:app", host=args.host, port=args.port, log_level="info")
    return 0


def _cmd_db_upgrade(_args: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    command.upgrade(config, "head")
    print("Database is up to date.")
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    import uuid

    from sqlalchemy.exc import OperationalError, ProgrammingError

    from adjudicator.database import get_session_factory
    from adjudicator.importer import ImportRefused, collect_files, import_run
    from adjudicator.parsers import LABELS, ParseError

    try:
        tenant_id = uuid.UUID(args.tenant) if args.tenant else None
    except ValueError:
        print(
            f"error: --tenant must be a tenant id (a UUID), not {args.tenant!r}.", file=sys.stderr
        )
        return 2
    try:
        files = collect_files(args.tool, Path(args.path))
    except FileNotFoundError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if not files:
        print(f"error: no {LABELS[args.tool]} results files found in {args.path}.", file=sys.stderr)
        return 2
    failures = 0
    with get_session_factory()() as session:
        for path in files:
            try:
                outcome = import_run(
                    session,
                    tool=args.tool,
                    data=path.read_bytes(),
                    data_dir=get_settings().data_dir,
                    tenant_id=tenant_id,
                    actor="owner via CLI",
                )
            except (ParseError, ImportRefused) as error:
                session.rollback()
                failures += 1
                print(f"refused  {path.name}: {error}", file=sys.stderr)
                continue
            except (OperationalError, ProgrammingError):
                print(
                    "error: the database isn't set up. Run `adj db upgrade` first.", file=sys.stderr
                )
                return 2
            label = "imported" if outcome.created else "present "
            print(f"{label} {path.name}: {outcome.message}")
    return 1 if failures else 0


def _cmd_ledger_verify(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.ledger import verify_database

    with get_session_factory()() as session:
        report = verify_database(
            session, get_settings().data_dir, check_artifacts=not args.skip_artifacts
        )
    if report.ok:
        print(report.message)
        if report.head_hash:
            print(f"Head: entry {report.head_seq}, {report.head_hash}")
        return 0
    print(f"Ledger verification FAILED. {report.message}", file=sys.stderr)
    print(f"Entries before the break that verified: {report.checked}.", file=sys.stderr)
    return 1


def _cmd_demo_seed(args: argparse.Namespace) -> int:
    from adjudicator.demo import seed_demo

    return seed_demo(apply=args.apply)


def build_parser() -> argparse.ArgumentParser:
    settings = get_settings()
    parser = argparse.ArgumentParser(prog=CLI_NAME, description=PRODUCT_TAGLINE)
    parser.add_argument("--version", action="version", version=f"{PRODUCT_NAME} {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    version = commands.add_parser("version", help="Print the version.")
    version.set_defaults(handler=_cmd_version)

    serve = commands.add_parser("serve", help="Run the API server (loopback by default).")
    serve.add_argument("--host", default=settings.host)
    serve.add_argument("--port", type=int, default=settings.port)
    serve.set_defaults(handler=_cmd_serve)

    db = commands.add_parser("db", help="Database maintenance.")
    db_commands = db.add_subparsers(dest="db_command", required=True, metavar="ACTION")
    upgrade = db_commands.add_parser("upgrade", help="Apply all migrations.")
    upgrade.set_defaults(handler=_cmd_db_upgrade)

    importer = commands.add_parser("import", help="Import tool output (a file or a folder).")
    import_tools = importer.add_subparsers(dest="tool", required=True, metavar="TOOL")
    for tool, label in (
        ("scubagear", "ScubaGear ScubaResults_*.json"),
        ("maester", "Maester TestResults-*.json"),
    ):
        tool_parser = import_tools.add_parser(tool, help=f"Import {label} files.")
        tool_parser.add_argument(
            "path", metavar="PATH", help="A results file, or a folder to search."
        )
        tool_parser.add_argument("--tenant", help="Tenant id. Default: detect from the file.")
        tool_parser.set_defaults(handler=_cmd_import)

    ledger = commands.add_parser("ledger", help="The evidence ledger.")
    ledger_commands = ledger.add_subparsers(dest="ledger_command", required=True, metavar="ACTION")
    verify = ledger_commands.add_parser(
        "verify", help="Re-walk the hash chain and check every signature and artifact hash."
    )
    verify.add_argument(
        "--skip-artifacts", action="store_true", help="Don't re-hash artifact files on disk."
    )
    verify.set_defaults(handler=_cmd_ledger_verify)

    demo = commands.add_parser("demo", help="Fictional demo data.")
    demo_commands = demo.add_subparsers(dest="demo_command", required=True, metavar="ACTION")
    seed = demo_commands.add_parser("seed", help="Seed the fictional Harbourline demo tenant.")
    seed.add_argument("--apply", action="store_true", help="Write changes (default is a dry run).")
    seed.set_defaults(handler=_cmd_demo_seed)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler: Handler = args.handler
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
