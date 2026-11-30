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
