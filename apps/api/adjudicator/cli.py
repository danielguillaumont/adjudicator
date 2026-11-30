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


def _cmd_db_upgrade(args: argparse.Namespace) -> int:
    from alembic import command
    from alembic.config import Config

    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "migrations"))
    command.upgrade(config, "head")
    print("Database is up to date.")
    if args.no_catalogs:
        return 0
    return _cmd_catalog_sync(args)


def _cmd_catalog_validate(_args: argparse.Namespace) -> int:
    from adjudicator.catalogs import CatalogError, load_bundle

    try:
        bundle = load_bundle(get_settings().catalog_dir)
    except CatalogError as exc:
        print(f"Catalog check FAILED. {exc}", file=sys.stderr)
        return 1
    for catalog in bundle.catalogs:
        kind = "full text" if catalog.text_included else "IDs and neutral titles only"
        print(f"ok  {catalog.key:16} {len(catalog.controls):4} controls  {kind}")
    for mapping_file in bundle.mapping_files:
        count = len(mapping_file.mappings)
        print(f"ok  mappings/{mapping_file.file_name}: {count} curated mappings")
    return 0


def _cmd_catalog_sync(_args: argparse.Namespace) -> int:
    from adjudicator.catalogs import CatalogError, load_bundle
    from adjudicator.database import get_session_factory
    from adjudicator.frameworks import sync_catalogs

    settings = get_settings()
    try:
        bundle = load_bundle(settings.catalog_dir)
    except CatalogError as exc:
        print(f"Catalog sync refused. {exc}", file=sys.stderr)
        return 1
    with get_session_factory()() as session:
        report = sync_catalogs(session, bundle, data_dir=settings.data_dir)
    print(report.message())
    return 0


def _cmd_catalog_list(_args: argparse.Namespace) -> int:
    from sqlalchemy import func, select

    from adjudicator.database import get_session_factory
    from adjudicator.models import Control, Framework

    with get_session_factory()() as session:
        rows = session.execute(
            select(Framework, func.count(Control.id), func.count(Control.owner_text))
            .outerjoin(Control)
            .group_by(Framework.id)
            .order_by(Framework.key)
        ).all()
    if not rows:
        print("No frameworks loaded. Run `adj catalog sync`.")
        return 0
    for framework, controls, owner in rows:
        text = "full text" if framework.text_included else f"IDs only, your text on {owner}"
        print(f"{framework.key:16} {controls:4} controls  {text}  ({framework.name})")
    return 0


def _cmd_catalog_import_text(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.frameworks import OwnerTextProblem, import_owner_text, parse_owner_text

    path = Path(args.file)
    if not path.is_file():
        print(f"refused  {path}: no such file.", file=sys.stderr)
        return 2
    try:
        rows = parse_owner_text(path.read_bytes(), path.name)
        with get_session_factory()() as session:
            report = import_owner_text(session, args.framework, rows)
    except OwnerTextProblem as exc:
        print(f"refused  {path.name}: {exc}", file=sys.stderr)
        return 1
    # Never echo the text itself: it is the owner's licensed copy.
    print(
        f"Attached your text to {report.updated} {report.framework} controls. "
        "It stays in your local database and is never exported unless you opt in."
    )
    if report.unknown_refs:
        shown = ", ".join(report.unknown_refs[:10])
        extra = len(report.unknown_refs) - 10
        more = f" and {extra} more" if extra > 0 else ""
        print(f"Skipped {len(report.unknown_refs)} unknown references: {shown}{more}.")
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
    upgrade = db_commands.add_parser(
        "upgrade", help="Apply all migrations, then load the framework catalogs."
    )
    upgrade.add_argument(
        "--no-catalogs", action="store_true", help="Only migrate; skip the catalog sync."
    )
    upgrade.set_defaults(handler=_cmd_db_upgrade)

    catalog = commands.add_parser("catalog", help="Framework catalogs and curated mappings.")
    catalog_commands = catalog.add_subparsers(
        dest="catalog_command", required=True, metavar="ACTION"
    )
    catalog_commands.add_parser(
        "validate", help="Check every catalog and mapping file (no database needed)."
    ).set_defaults(handler=_cmd_catalog_validate)
    catalog_commands.add_parser(
        "sync", help="Load catalogs and curated mappings into the database."
    ).set_defaults(handler=_cmd_catalog_sync)
    catalog_commands.add_parser("list", help="List loaded frameworks.").set_defaults(
        handler=_cmd_catalog_list
    )
    import_text = catalog_commands.add_parser(
        "import-text",
        help="Attach your own licensed control text to an IDs-only framework (stays local).",
    )
    import_text.add_argument(
        "framework", metavar="FRAMEWORK", help="Framework key, for example iso-27001-2022."
    )
    import_text.add_argument(
        "file", metavar="FILE", help="A .csv file (columns ref,text) or a .json {ref: text}."
    )
    import_text.set_defaults(handler=_cmd_catalog_import_text)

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
