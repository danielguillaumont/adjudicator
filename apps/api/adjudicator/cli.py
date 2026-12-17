"""Command-line interface: ``adjudicator`` (alias ``adj``)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from adjudicator import __version__
from adjudicator.branding import CLI_NAME, PRODUCT_NAME, PRODUCT_TAGLINE
from adjudicator.config import get_settings

API_DIR = Path(__file__).resolve().parents[1]

Handler = Callable[[argparse.Namespace], int]


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"{PRODUCT_NAME} {__version__}")
    return 0


LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def serve_problem(host: str, *, require_login: bool, published_on_loopback: bool) -> str | None:
    """Why serving on ``host`` is refused, or None. Off loopback, login is required."""
    if host in LOOPBACK_HOSTS or require_login or published_on_loopback:
        return None
    return (
        f"Refusing to listen on {host} without owner login: anyone who can reach it could "
        "use Adjudicator. Set ADJ_REQUIRE_LOGIN=1 and run `adj owner set-password` first, "
        "or listen on 127.0.0.1."
    )


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    problem = serve_problem(
        args.host,
        require_login=get_settings().require_login,
        published_on_loopback=args.published_on_loopback,
    )
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    uvicorn.run("adjudicator.main:app", host=args.host, port=args.port, log_level="info")
    return 0


def _read_new_password(args: argparse.Namespace) -> str | None:
    import getpass

    if args.password_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("New owner password: ")
    second = getpass.getpass("Repeat it: ")
    if first != second:
        print("error: The passwords don't match. Nothing was changed.", file=sys.stderr)
        return None
    return first


def _cmd_owner_set_password(args: argparse.Namespace) -> int:
    from adjudicator.auth_store import AuthProblem, set_owner_password
    from adjudicator.database import get_session_factory

    password = _read_new_password(args)
    if password is None:
        return 1
    with get_session_factory()() as session:
        try:
            account = set_owner_password(
                session,
                username=args.username,
                password=password,
                data_dir=get_settings().data_dir,
                actor="owner via CLI",
            )
        except AuthProblem as error:
            print(f"error: {error} Nothing was changed.", file=sys.stderr)
            return 1
        print(f"Owner password set for '{account.username}'. Every session is signed out.")
        if not get_settings().require_login:
            print("Sign-in is still off. Set ADJ_REQUIRE_LOGIN=1 to require it.")
    return 0


def _cmd_alerts_run(args: argparse.Namespace) -> int:
    from adjudicator.alerts import KIND_LABELS
    from adjudicator.alerts_store import channels, dispatch, preview
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound

    settings = get_settings()
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.dry_run:
            alerts, pending = preview(session, tenant)
            print(f"{len(alerts)} current alert(s) for {tenant.display_name}:")
            for alert in alerts:
                print(f"  [{KIND_LABELS.get(alert.kind, alert.kind)}] {alert.title}")
            for channel in channels(session, tenant):
                count = len(pending.get(channel.id, []))
                state = "off" if not channel.enabled else f"{count} to send"
                print(f"Channel '{channel.name}' ({channel.kind}): {state}")
            print("Dry run: nothing was sent.")
            return 0
        results = dispatch(session, tenant, public_url=settings.public_url)
        if not results:
            print("No alert channels are on. Add one under Setup -> Alerts.")
        failed = 0
        for result in results:
            if result.status == "failed":
                failed += 1
                print(f"Channel '{result.channel_name}': FAILED. {result.error}")
            elif result.status == "sent":
                print(f"Channel '{result.channel_name}': sent {result.alert_count} alert(s).")
            else:
                print(f"Channel '{result.channel_name}': nothing new.")
    return 1 if failed else 0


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


def _read_oscal(path_text: str, model: str) -> tuple[dict[str, object], Path, str]:
    from adjudicator.oscal_import import OscalProblem, load, sha256_of

    path = Path(path_text)
    if not path.is_file():
        raise OscalProblem(f"{path}: no such file.")
    data = path.read_bytes()
    return load(data, model=model, file_name=path.name), path, sha256_of(data)


def _cmd_catalog_import_oscal(args: argparse.Namespace) -> int:
    from adjudicator.catalogs import CatalogError, load_bundle
    from adjudicator.database import get_session_factory
    from adjudicator.oscal_import import OscalProblem, catalog_from_oscal
    from adjudicator.oscal_store import import_catalog

    settings = get_settings()
    try:
        document, path, sha256 = _read_oscal(args.catalog, "catalog")
        profile, profile_path, profile_sha256 = (
            _read_oscal(args.profile, "profile") if args.profile else (None, None, None)
        )
        catalog = catalog_from_oscal(
            document,
            key=args.key,
            file_name=path.name,
            sha256=sha256,
            profile=profile,
            name=args.name,
            licence=args.licence,
            source=args.source or "",
        )
        reserved = {c.key for c in load_bundle(settings.catalog_dir).catalogs}
        with get_session_factory()() as session:
            _framework, report = import_catalog(
                session,
                catalog,
                data_dir=settings.data_dir,
                actor="owner via CLI",
                reserved=reserved,
                profile_file=profile_path.name if profile_path else None,
                profile_sha256=profile_sha256,
            )
    except (OscalProblem, CatalogError) as exc:
        print(f"refused  {exc}", file=sys.stderr)
        return 1
    print(
        f"Imported {catalog.key} ({catalog.name}, version {catalog.version}): "
        f"{len(catalog.controls)} controls, {report.controls_added} new, "
        f"{report.controls_updated} updated. Recorded in the ledger."
    )
    print("Map checks to it on the Frameworks screen, or import a crosswalk to derive mappings.")
    return 0


def _cmd_catalog_import_crosswalk(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.oscal_import import OscalProblem, crosswalk_from_oscal, oscal_ids
    from adjudicator.oscal_store import import_crosswalk

    settings = get_settings()
    try:
        document, path, sha256 = _read_oscal(args.mapping, "mapping-collection")
        source_ids = (
            oscal_ids(_read_oscal(args.source_catalog, "catalog")[0])
            if args.source_catalog
            else None
        )
        target_ids = (
            oscal_ids(_read_oscal(args.target_catalog, "catalog")[0])
            if args.target_catalog
            else None
        )
        crosswalk = crosswalk_from_oscal(
            document,
            source_framework=args.source,
            target_framework=args.target,
            source_ids=source_ids,
            target_ids=target_ids,
        )
        with get_session_factory()() as session:
            report = import_crosswalk(
                session,
                crosswalk,
                file_name=path.name,
                sha256=sha256,
                data_dir=settings.data_dir,
                actor="owner via CLI",
            )
    except OscalProblem as exc:
        print(f"refused  {exc}", file=sys.stderr)
        return 1
    print(
        f"Imported {crosswalk.name!r}: {report.pairs} pairs, {report.added} new "
        f"({args.source} -> {args.target})."
    )
    for label, refs in (("source", report.unknown_sources), ("target", report.unknown_targets)):
        if refs:
            shown = ", ".join(sorted(set(refs))[:10])
            print(f"Skipped {len(set(refs))} unknown {label} controls: {shown}.")
    derived = report.derived
    if derived is not None:
        print(
            f"Derived mappings: {derived.added} added, {derived.restored} restored, "
            f"{derived.withdrawn} withdrawn."
        )
    return 0


def _cmd_catalog_derive(_args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.oscal_store import derive_mappings

    settings = get_settings()
    with get_session_factory()() as session:
        report = derive_mappings(session, data_dir=settings.data_dir, actor="owner via CLI")
    print(
        f"Derived mappings: {report.added} added, {report.restored} restored, "
        f"{report.withdrawn} withdrawn." + ("" if report.changed else " Nothing changed.")
    )
    return 0


def _cmd_requests_import(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import DocketProblem
    from adjudicator.request_lists import RequestProblem, answer, import_list

    settings = get_settings()
    path = Path(args.file)
    if not path.is_file():
        print(f"refused  {path}: no such file.", file=sys.stderr)
        return 2
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
            request_list = import_list(
                session,
                tenant=tenant,
                title=args.title,
                data=path.read_bytes(),
                filename=path.name,
                actor="owner via CLI",
                data_dir=settings.data_dir,
                auditor=args.auditor,
                framework_key=args.framework,
            )
        except (RequestProblem, DocketProblem) as error:
            session.rollback()
            print(f"refused  {path.name}: {error}", file=sys.stderr)
            return 1
        view = answer(session, request_list)
        suggested = sum(1 for r in view.requests for link in r.links if link.status == "pending")
    print(
        f"Imported {len(view.requests)} requests into {view.title!r} (list {view.id}). "
        f"{suggested} suggested links are waiting for review on the Requests screen."
    )
    return 0


def _graph_provider(args: argparse.Namespace, tenant: Any, scope: str) -> Any:
    """A Graph token provider from --device-code or a certificate (never a client secret)."""
    from adjudicator.graph_auth import certificate_token_provider, device_code_token_provider

    settings = get_settings()
    client_id = args.client_id or settings.graph_client_id
    if not client_id:
        raise ValueError("no app (client) ID. Pass --client-id or set ADJ_GRAPH_CLIENT_ID.")
    if args.device_code:
        return device_code_token_provider(
            tenant=tenant.tenant_guid,
            client_id=client_id,
            scopes=(f"https://graph.microsoft.com/{scope}",),
        )
    certificate = args.certificate or settings.graph_certificate
    if certificate is None:
        raise ValueError(
            "pass --certificate PATH (a PEM with the private key and certificate) or "
            "--device-code. Client secrets are not supported."
        )
    return certificate_token_provider(
        tenant=tenant.tenant_guid, client_id=client_id, certificate=Path(certificate)
    )


def _store_ca(session: Any, tenant: Any, raw: dict[str, Any], actor: str) -> int:
    from adjudicator.ca_store import content, latest, store
    from adjudicator.conditional_access import diff

    before = latest(session, tenant)
    snapshot, created = store(
        session, tenant=tenant, raw=raw, data_dir=get_settings().data_dir, actor=actor
    )
    if not created:
        print("No change since the last Conditional Access snapshot; nothing stored.")
        return 0
    print(f"Stored a Conditional Access snapshot with {snapshot.policy_count} policies (ledgered).")
    if before is not None:
        data_dir = get_settings().data_dir
        changes = diff(
            content(session, data_dir, before)["policies"],
            content(session, data_dir, snapshot)["policies"],
        )
        for change in changes:
            for line in change["lines"]:
                print(f"  {change['name']}: {line}")
        if not changes:
            print("  Only timestamps changed.")
    return 0


def _cmd_collect_ca(args: argparse.Namespace) -> int:
    import json

    from adjudicator.ca_collect import PERMISSION, collect
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.graph_auth import SignInProblem
    from adjudicator.graph_client import GraphClient, GraphError

    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if not tenant.tenant_guid or tenant.is_demo:
            print(
                "error: this tenant has no Microsoft tenant ID yet (or is the fictional demo).",
                file=sys.stderr,
            )
            return 2
        try:
            with GraphClient(_graph_provider(args, tenant, PERMISSION)) as client:
                raw = collect(client, tenant_guid=str(tenant.tenant_guid))
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        except (SignInProblem, GraphError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.save:
            Path(args.save).write_text(json.dumps(raw, indent=1), encoding="utf-8")
            print(f"Saved the raw collection (NOT redacted) to {args.save}.")
        for item in raw.get("missing") or []:
            print(f"missing  {item.get('section')}: {item.get('reason')}", file=sys.stderr)
        return _store_ca(session, tenant, raw, "owner via CLI")


def _cmd_ca_import(args: argparse.Namespace) -> int:
    from adjudicator.ca_collect import RAW_SCHEMA
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.parsers.common import ParseError, decode_json

    try:
        raw = decode_json(Path(args.file).read_bytes(), tool_label="Conditional Access")
    except (OSError, ParseError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if not isinstance(raw, dict) or raw.get("schema") != RAW_SCHEMA or "takenAt" not in raw:
        print(
            f"error: this isn't a collection saved by adj collect ca ({RAW_SCHEMA}).",
            file=sys.stderr,
        )
        return 1
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if (
            tenant.tenant_guid
            and str(raw.get("tenantId")).lower() != str(tenant.tenant_guid).lower()
        ):
            print("error: this collection is from a different Microsoft tenant.", file=sys.stderr)
            return 1
        return _store_ca(session, tenant, raw, "owner via CLI")


def _cmd_ca_show(args: argparse.Namespace) -> int:
    from adjudicator.ca_store import content, latest, view
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound

    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        snapshot = latest(session, tenant)
        if snapshot is None:
            print("No Conditional Access snapshot yet. Run `adj collect ca`.")
            return 0
        print(f"Conditional Access on {snapshot.taken_at:%Y-%m-%d %H:%M} UTC:")
        for policy in view(content(session, get_settings().data_dir, snapshot)):
            print(f"  [{policy['stateLabel']}] {policy['name']}: {policy['text']}")
    return 0


def _store_posture(session: Any, tenant: Any, raw: dict[str, Any], actor: str) -> int:
    from adjudicator.posture_collect import AUTH_METHODS_SCHEMA, SECURE_SCORE_SCHEMA
    from adjudicator.posture_store import record_scores, store_auth_methods

    data_dir = get_settings().data_dir
    if raw.get("schema") == AUTH_METHODS_SCHEMA:
        _snap, created, changes = store_auth_methods(
            session, tenant=tenant, raw=raw, data_dir=data_dir, actor=actor
        )
        if not created:
            print("No change since the last authentication methods snapshot; nothing stored.")
        else:
            print("Stored the authentication methods policy (ledgered).")
            for line in changes:
                print(f"  {line}")
        return 0
    if raw.get("schema") == SECURE_SCORE_SCHEMA:
        added = record_scores(session, tenant=tenant, raw=raw, data_dir=data_dir, actor=actor)
        print(
            f"Kept {added} new day(s) of Microsoft Secure Score (ledgered)."
            if added
            else "No new Secure Score days."
        )
        return 0
    print(
        "error: this isn't an authentication-methods or Secure Score collection.", file=sys.stderr
    )
    return 1


def _collect_posture(args: argparse.Namespace, which: str) -> int:
    import json

    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.graph_auth import SignInProblem
    from adjudicator.graph_client import GraphClient, GraphError
    from adjudicator.posture_collect import (
        AUTH_METHODS_PERMISSION,
        SECURE_SCORE_PERMISSION,
        collect_auth_methods,
        collect_secure_scores,
    )

    permission = AUTH_METHODS_PERMISSION if which == "auth" else SECURE_SCORE_PERMISSION
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if not tenant.tenant_guid or tenant.is_demo:
            print(
                "error: this tenant has no Microsoft tenant ID yet (or is the fictional demo).",
                file=sys.stderr,
            )
            return 2
        try:
            with GraphClient(_graph_provider(args, tenant, permission)) as client:
                collect = collect_auth_methods if which == "auth" else collect_secure_scores
                raw = collect(client, tenant_guid=str(tenant.tenant_guid))
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        except (SignInProblem, GraphError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.save:
            Path(args.save).write_text(json.dumps(raw, indent=1), encoding="utf-8")
            print(f"Saved the raw collection (NOT redacted) to {args.save}.")
        return _store_posture(session, tenant, raw, "owner via CLI")


def _cmd_collect_auth_methods(args: argparse.Namespace) -> int:
    return _collect_posture(args, "auth")


def _cmd_collect_secure_score(args: argparse.Namespace) -> int:
    return _collect_posture(args, "score")


def _cmd_posture_import(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.parsers.common import ParseError, decode_json

    try:
        raw = decode_json(Path(args.file).read_bytes(), tool_label="collection")
    except (OSError, ParseError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if not isinstance(raw, dict) or "takenAt" not in raw:
        print("error: this isn't a collection saved by adj collect.", file=sys.stderr)
        return 1
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if (
            tenant.tenant_guid
            and str(raw.get("tenantId")).lower() != str(tenant.tenant_guid).lower()
        ):
            print("error: this collection is from a different Microsoft tenant.", file=sys.stderr)
            return 1
        return _store_posture(session, tenant, raw, "owner via CLI")


def _cmd_checks_list(args: argparse.Namespace) -> int:
    from adjudicator.checks import CheckProblem
    from adjudicator.checks_store import checks_for

    try:
        checks = checks_for(get_settings())
    except CheckProblem as problem:
        print(f"Check problem: {problem}", file=sys.stderr)
        return 1
    for check in checks:
        print(f"{check.id:14} {check.title} [{check.origin}]")
        print(f"{'':14} {check.rule_text()}")
    return 0


def _cmd_checks_test(args: argparse.Namespace) -> int:
    """Run every check's cases: fictional records with the outcome they must give."""
    from adjudicator.checks import CheckProblem, check_cases, load_checks
    from adjudicator.checks_store import check_dirs

    dirs = [Path(d) for d in args.checks] if args.checks else check_dirs(get_settings())
    try:
        checks = load_checks(dirs)
    except CheckProblem as problem:
        print(f"Check problem: {problem}", file=sys.stderr)
        return 1
    problems = check_cases(checks)
    for failure in problems:
        print(f"FAIL {failure}")
    cases = sum(len(c.cases) for c in checks)
    if problems:
        print(f"{len(problems)} of {cases} case(s) failed across {len(checks)} check(s).")
        return 1
    print(f"All {cases} case(s) of {len(checks)} check(s) give their expected outcome.")
    return 0


def _cmd_checks_run(args: argparse.Namespace) -> int:
    """Evaluate every check against the latest identity snapshot and import the results."""
    import json
    from datetime import UTC, datetime

    from adjudicator.campaigns import latest_snapshot
    from adjudicator.checks import CheckProblem, load_checks, run_document
    from adjudicator.checks_store import checks_for, ensure_tenant_mappings, run_checks
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.importer import ImportRefused, import_run
    from adjudicator.parsers import ParseError

    settings = get_settings()
    try:
        checks = checks_for(settings)
    except CheckProblem as problem:
        print(f"Check problem: {problem}", file=sys.stderr)
        return 1
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        snapshot = latest_snapshot(session, tenant)
        if snapshot is None:
            print(
                "error: no identity snapshot yet. Run `adj collect identity` first.",
                file=sys.stderr,
            )
            return 1
        results = run_checks(session, snapshot, tenant, checks, settings.data_dir)
        document = run_document(
            results,
            executed_at=datetime.now(UTC),
            tenant_guid=str(tenant.tenant_guid) if tenant.tenant_guid else None,
            tenant_name=tenant.display_name,
            tenant_domain=tenant.primary_domain,
            snapshot_id=str(snapshot.id),
        )
        try:
            outcome = import_run(
                session,
                tool="checks",
                data=json.dumps(document).encode("utf-8"),
                data_dir=settings.data_dir,
                tenant_id=tenant.id,
                actor="owner via CLI",
            )
        except (ParseError, ImportRefused) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        own = load_checks([settings.data_dir / "checks"])  # the tenant's own, not built-in
        added = ensure_tenant_mappings(
            session, own, actor="owner via CLI", data_dir=settings.data_dir
        )
        for result in results:
            print(f"{result.outcome:8} {result.check.id:14} {result.reason}")
        print(outcome.message)
        if added:
            print(f"Mapped {added} of your own check(s) to the controls they name (ledgered).")
    return 0


def _cmd_sod_test(args: argparse.Namespace) -> int:
    """Check every rule's expect block against the fixtures it names."""

    from adjudicator.config import ROOT_DIR
    from adjudicator.sod import Match, RuleProblem, check_expectations, load_rules
    from adjudicator.sod_fixtures import fixture_matches
    from adjudicator.sod_store import rule_dirs

    settings = get_settings()
    dirs = [Path(d) for d in args.rules] if args.rules else rule_dirs(settings)
    try:
        rules = load_rules(dirs)
    except RuleProblem as problem:
        print(f"Rule problem: {problem}", file=sys.stderr)
        return 1
    fixtures_root = Path(args.fixtures) if args.fixtures else ROOT_DIR / "fixtures"
    names = sorted({r.expect.fixture for r in rules if r.expect is not None})
    matches: dict[str, list[Match]] = {}
    resolvers: dict[str, Callable[[str], frozenset[str]]] = {}
    for name in names:
        folder = fixtures_root / name
        if not (folder / "snapshot.json").is_file():
            continue
        matches[name], resolvers[name] = fixture_matches(folder, rules)
    problems: list[str] = []
    for name in names:
        subset = [r for r in rules if r.expect is not None and r.expect.fixture == name]
        problems += check_expectations(
            subset, matches, resolvers.get(name, lambda n: frozenset({n}))
        )
    tested = sum(1 for r in rules if r.expect is not None)
    for failure in problems:
        print(f"FAIL {failure}")
    if problems:
        print(f"{len(problems)} expectation(s) failed across {tested} rule(s) with expect blocks.")
        return 1
    print(f"All {tested} rule(s) with expect blocks behave as expected ({len(rules)} loaded).")
    return 0


def _cmd_sod_list(args: argparse.Namespace) -> int:
    from adjudicator.sod import RuleProblem
    from adjudicator.sod_store import rules_for

    try:
        rules = rules_for(get_settings())
    except RuleProblem as problem:
        print(f"Rule problem: {problem}", file=sys.stderr)
        return 1
    for rule in rules:
        sides = " + ".join(side.name for side in rule.sides)
        print(f"{rule.id:14} {rule.title} ({sides}) [{rule.origin}]")
    return 0


def _cmd_requests_show(args: argparse.Namespace) -> int:
    import uuid

    from adjudicator.database import get_session_factory
    from adjudicator.models import RequestList
    from adjudicator.request_lists import REQUEST_LABELS, answer

    with get_session_factory()() as session:
        request_list = session.get(RequestList, uuid.UUID(args.list_id))
        if request_list is None:
            print("No such request list.", file=sys.stderr)
            return 1
        view = answer(session, request_list)
    counts = view.counts
    print(
        f"{view.title}: {counts['provided']} provided, {counts['partial']} partial, "
        f"{counts['missing']} missing."
    )
    for request in view.requests:
        print(f"  {request.ref:10} {REQUEST_LABELS[request.status]:9} {request.reason}")
    return 0


def _cmd_requests_export(args: argparse.Namespace) -> int:
    import uuid

    from adjudicator.database import get_session_factory
    from adjudicator.models import RequestList
    from adjudicator.request_lists import answer, export

    with get_session_factory()() as session:
        request_list = session.get(RequestList, uuid.UUID(args.list_id))
        if request_list is None:
            print("No such request list.", file=sys.stderr)
            return 1
        data = export(answer(session, request_list), args.format)
    out = Path(args.out or f"answered-requests.{args.format}")
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data):,} bytes).")
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    import uuid

    from sqlalchemy.exc import OperationalError, ProgrammingError

    from adjudicator.database import get_session_factory
    from adjudicator.importer import ImportRefused, collect_files, import_runs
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
                outcomes = import_runs(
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
            for outcome in outcomes:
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


def _cmd_ledger_checkpoint(_args: argparse.Namespace) -> int:
    from adjudicator import checkpoints
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        try:
            made = checkpoints.create(session, data_dir=get_settings().data_dir, actor="cli")
        except checkpoints.CheckpointProblem as error:
            print(str(error), file=sys.stderr)
            return 1
    word = "Checkpoint" if made.created else "Nothing new since checkpoint"
    print(f"{word} {made.seq}: entries 1 to {made.tree_size}, root {made.root_hash}")
    return 0


def _cmd_ledger_proof(args: argparse.Namespace) -> int:
    from adjudicator import checkpoints
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        try:
            proof = checkpoints.inclusion(session, args.seq, args.checkpoint)
        except checkpoints.CheckpointProblem as error:
            print(str(error), file=sys.stderr)
            return 1
    print(json.dumps(proof, indent=2))
    return 0 if checkpoints.verify_inclusion_document(proof) else 1


def _cmd_ledger_timestamp(args: argparse.Namespace) -> int:
    from adjudicator import checkpoints, timestamping
    from adjudicator import timestamps as ts
    from adjudicator.database import get_session_factory

    with get_session_factory()() as session:
        try:
            record = timestamping.timestamp_with_settings(
                session, actor="cli", checkpoint_seq=args.checkpoint
            )
        except (
            timestamping.TimestampingOff,
            ts.TimestampError,
            checkpoints.CheckpointProblem,
        ) as error:
            print(str(error), file=sys.stderr)
            return 1
    print(
        f"Checkpoint {record.checkpoint_seq} timestamped by {record.tsa} at {record.gen_time} "
        f"(ledger entry {record.seq})."
    )
    return 0


def _cmd_ledger_verify_timestamps(_args: argparse.Namespace) -> int:
    from adjudicator import timestamping
    from adjudicator.database import get_session_factory

    settings = get_settings()
    roots = timestamping.configured_roots(settings.data_dir, settings.tsa_roots)
    with get_session_factory()() as session:
        results = timestamping.verify_all(session, settings.data_dir, roots)
    if not results:
        print("No timestamped checkpoints.")
        return 0
    for result in results:
        print(f"{'ok    ' if result.ok else 'FAILED'} entry {result.seq}: {result.message}")
    return 0 if all(r.ok for r in results) else 1


def _cmd_ledger_key(_args: argparse.Namespace) -> int:
    from adjudicator.keys import public_key_id, public_key_pem
    from adjudicator.ledger import stored_public_key

    key = stored_public_key(get_settings().data_dir)
    if key is None:
        print("No ledger key yet. It is created with the first ledger entry.", file=sys.stderr)
        return 1
    print(f"Key ID: {public_key_id(key)}")
    print("Give auditors this ID; they check writs with `verify.py WRIT.zip --key-id ID`.")
    print(public_key_pem(key), end="")
    return 0


def _policy_repo(args: argparse.Namespace) -> Any:
    from adjudicator.policy_repo import read_repo

    return read_repo(Path(args.repo))


def _cmd_policy_export(args: argparse.Namespace) -> int:
    """Write Adjudicator's current policy as repository files (a starting point)."""
    from datetime import UTC, datetime

    from adjudicator.database import get_session_factory
    from adjudicator.policy_repo import write_repo
    from adjudicator.policy_store import current

    root = Path(args.repo)
    if root.exists() and any(root.glob("*.toml")) and not args.force:
        print(f"{root} already holds policy files. Use --force to overwrite them.", file=sys.stderr)
        return 1
    settings = get_settings()
    with get_session_factory()() as session:
        tenant = _find_tenant(session, args.tenant)
        if tenant is None:
            return 1
        repo = current(session, tenant, settings.data_dir, now=datetime.now(UTC))
    written = write_repo(root, repo)
    print(f"Wrote {len(written)} files to {root}. Commit them, then run `adj policy plan`.")
    return 0


def _print_policy_plan(plan: Any) -> None:
    from adjudicator.policy_repo import summary

    print(f"Tenant: {plan.tenant.display_name} ({plan.tenant.primary_domain})")
    for note in plan.notes:
        print(f"Note: {note}")
    for change in plan.changes:
        print(f"  {change.text}")
    print(summary(plan.changes))
    for problem in plan.problems:
        print(f"Problem: {problem}")


def _cmd_policy_plan(args: argparse.Namespace) -> int:
    """What a sync would change. Nothing is applied."""
    from adjudicator.database import get_session_factory
    from adjudicator.policy_repo import PolicyProblem
    from adjudicator.policy_store import plan

    settings = get_settings()
    try:
        repo = _policy_repo(args)
        with get_session_factory()() as session:
            result = plan(
                session, repo, data_dir=settings.data_dir, catalog_dir=settings.catalog_dir
            )
            _print_policy_plan(result)
    except PolicyProblem as problem:
        print(f"Policy problem: {problem}", file=sys.stderr)
        return 1
    if result.problems:
        print("Nothing would be applied until the problems are fixed.")
        return 1
    print("Nothing was applied. Run `adj policy sync` to apply.")
    return 0


def _cmd_policy_sync(args: argparse.Namespace) -> int:
    """Apply the repository at its current commit and ledger the sync."""
    from adjudicator.database import get_session_factory
    from adjudicator.policy_git import PolicyGitProblem, read_state
    from adjudicator.policy_repo import PolicyProblem, summary
    from adjudicator.policy_store import latest, sync, tenant_for

    settings = get_settings()
    try:
        repo = _policy_repo(args)
        with get_session_factory()() as session:
            previous = latest(session, tenant_for(session, repo.doc["tenant"]))
            git = read_state(Path(args.repo), since=previous.commit_sha if previous else None)
            result = sync(
                session, repo, git, data_dir=settings.data_dir, catalog_dir=settings.catalog_dir
            )
    except (PolicyProblem, PolicyGitProblem) as problem:
        print(f"Policy problem: {problem}", file=sys.stderr)
        return 1
    for note in result.notes:
        print(f"Note: {note}")
    for change in result.changes:
        print(f"  {change.text}")
    if result.sync is None:
        print("Nothing to apply.")
        return 0
    print(
        f"Applied commit {git.head.sha[:12]} by {git.head.author}: {summary(result.changes)} "
        "Ledgered as policy.synced."
    )
    return 0


def _cmd_policy_drift(args: argparse.Namespace) -> int:
    """Changes made in Adjudicator since the last sync."""
    from adjudicator.database import get_session_factory
    from adjudicator.policy_store import drift, latest

    settings = get_settings()
    with get_session_factory()() as session:
        tenant = _find_tenant(session, args.tenant)
        if tenant is None:
            return 1
        last = latest(session, tenant)
        lines = drift(session, tenant, settings.data_dir)
    if last is None or lines is None:
        print("This tenant has never been synced from a policy repository.")
        return 0
    print(f"Last sync: commit {last.commit_sha[:12]} by {last.author}.")
    for line in lines:
        print(f"  {line}")
    print("No drift." if not lines else f"{len(lines)} difference(s) from the repository.")
    return 1 if lines and args.fail_on_drift else 0


def _cmd_documents_list(args: argparse.Namespace) -> int:
    """Every policy document with its review state, overdue first."""
    from datetime import UTC, datetime

    from adjudicator.database import get_session_factory
    from adjudicator.documents_store import overview

    with get_session_factory()() as session:
        tenant = _find_tenant(session, args.tenant)
        if tenant is None:
            return 1
        rows = overview(session, tenant, datetime.now(UTC))
    if not rows:
        print("No policy documents yet. Add them in the app (Policy documents).")
        return 0
    for row in rows:
        print(f"{row['stateLabel'] or 'Not reviewed':12} {row['title']} (version {row['version']})")
        print(f"{'':12} {row['reason']} Owner: {row['owner']}; reviewed {row['cadence']}.")
    overdue = sum(1 for r in rows if r["state"] == "overdue")
    return 1 if overdue and args.fail_on_overdue else 0


def _cmd_documents_review(args: argparse.Namespace) -> int:
    """Record a review of a policy document (ledgered)."""
    from sqlalchemy import select

    from adjudicator.database import get_session_factory
    from adjudicator.documents import DocumentProblem
    from adjudicator.documents_store import record_review
    from adjudicator.models import PolicyDocument

    settings = get_settings()
    with get_session_factory()() as session:
        tenant = _find_tenant(session, args.tenant)
        if tenant is None:
            return 1
        document = session.scalar(
            select(PolicyDocument).where(
                PolicyDocument.tenant_id == tenant.id, PolicyDocument.title == args.title
            )
        )
        if document is None:
            print(f"No policy document called {args.title!r}.", file=sys.stderr)
            return 1
        try:
            record_review(
                session,
                document,
                reviewer=args.reviewer,
                version=args.version,
                note=args.note or "",
                actor=f"cli:{args.reviewer}",
                data_dir=settings.data_dir,
            )
        except DocumentProblem as problem:
            print(f"Review refused: {problem}", file=sys.stderr)
            return 1
    print(f"Review of “{args.title}” (version {args.version}) recorded in the ledger.")
    return 0


def _find_tenant(session: Any, value: str | None) -> Any:
    """A tenant by id, primary domain or display name; the only one when omitted."""
    import uuid

    from sqlalchemy import func, or_, select

    from adjudicator.dockets import resolve_tenant
    from adjudicator.models import Tenant

    if value is None:
        return resolve_tenant(session, None)
    try:
        return resolve_tenant(session, uuid.UUID(value))
    except ValueError:
        pass
    matches = list(
        session.scalars(
            select(Tenant).where(
                or_(
                    func.lower(Tenant.primary_domain) == value.lower(),
                    func.lower(Tenant.display_name) == value.lower(),
                )
            )
        )
    )
    if len(matches) != 1:
        from adjudicator.dockets import NotFound

        raise NotFound(f"No single tenant matches {value!r}. Use its id or primary domain.")
    return matches[0]


def _cmd_export_oscal(args: argparse.Namespace) -> int:
    import json

    from adjudicator import oscal_export
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import DocketProblem, get_framework
    from adjudicator.models import utcnow
    from adjudicator.writ import WritRefused, collect, parse_period

    settings = get_settings()
    now = utcnow()
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
            framework = get_framework(session, args.framework)
            period = parse_period(args.period_from, args.period_to, today=now.date())
            content = collect(
                session,
                data_dir=settings.data_dir,
                tenant=tenant,
                framework=framework,
                period=period,
                actor="owner via CLI",
                now=now,
            )
        except (DocketProblem, WritRefused) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
    if args.kind == "poam":
        document = oscal_export.poam(content)
        if document is None:
            print(
                "Nothing is open for this period (no Failing, Partial or Conflicting control "
                "and no active exception), so there is no POA&M to export."
            )
            return 0
    else:
        document = oscal_export.assessment_results(content)
    name = (
        f"oscal-{args.kind}-{tenant.primary_domain}-{framework.key}-"
        f"{period.start}-to-{period.end}.json"
    )
    out = Path(args.out) if args.out else Path.cwd() / name
    if out.is_dir():
        out = out / name
    out.write_text(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {out} (OSCAL {oscal_export.OSCAL_VERSION} {args.kind}).")
    print("It is unsigned. The signed copy is inside a writ (adj export writ), under oscal/.")
    return 0


def _cmd_export_writ(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import DocketProblem, get_framework
    from adjudicator.models import utcnow
    from adjudicator.writ import WritRefused, export_writ, parse_period

    settings = get_settings()
    now = utcnow()
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
            framework = get_framework(session, args.framework)
            period = parse_period(args.period_from, args.period_to, today=now.date())
        except (DocketProblem, WritRefused) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if args.include_raw:
            print(
                "WARNING: --include-raw adds the raw tool output, which is NOT redacted: it "
                "contains user names, object IDs and IP addresses.",
                file=sys.stderr,
            )
        try:
            writ = export_writ(
                session,
                data_dir=settings.data_dir,
                tenant=tenant,
                framework=framework,
                period=period,
                include_raw=args.include_raw,
                actor="owner via CLI",
                now=now,
            )
        except WritRefused as error:
            session.rollback()
            print(f"error: {error}", file=sys.stderr)
            return 1
    out = Path(args.out) if args.out else Path.cwd() / writ.file_name
    if out.is_dir():
        out = out / writ.file_name
    out.write_bytes(writ.data)
    ledger = writ.manifest["ledger"]
    print(f"Wrote {out} ({len(writ.data):,} bytes, {len(writ.manifest['files']) + 1} files).")
    print(
        f"Proves {ledger['entries']} ledger entries in checkpoint {ledger['checkpointSeq']} "
        f"(entries 1 to {ledger['treeSize']}); recorded as ledger entry "
        f"{writ.ledger_seq}. Key ID {writ.manifest['publicKey']['keyId']}."
    )
    print(f"Verify it: adj verify {out.name}")
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    from adjudicator.writ_verify import main as verify_main

    argv = [str(args.writ)] + (["--key-id", args.key_id] if args.key_id else [])
    return verify_main(argv)


def _cmd_demo_seed(args: argparse.Namespace) -> int:
    from adjudicator.demo import seed_demo

    return seed_demo(apply=args.apply)


def _print_snapshot(outcome: Any) -> None:
    snapshot = outcome.snapshot
    print(outcome.message)
    for gap in snapshot.missing_scopes or []:
        print(f"  missing  {gap['section']}: {gap['reason']}")
    for name, reason in sorted((snapshot.unknowns or {}).items()):
        print(f"  unknown  {name}: {reason}")


def _cmd_collect_identity(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.graph_auth import (
        SignInProblem,
        certificate_token_provider,
        device_code_token_provider,
    )
    from adjudicator.graph_client import GraphClient, GraphError
    from adjudicator.identity_collect import collect
    from adjudicator.identity_store import SnapshotRefused, store_snapshot

    settings = get_settings()
    client_id = args.client_id or settings.graph_client_id
    if not client_id:
        print(
            "error: no app (client) ID. Pass --client-id or set ADJ_GRAPH_CLIENT_ID "
            "(see docs/graph-permissions.md).",
            file=sys.stderr,
        )
        return 2
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if not tenant.tenant_guid:
            print(
                f"error: {tenant.display_name} has no Microsoft tenant ID yet. Import a Maester "
                "or ScubaGear run for it first, so the tenant ID is known.",
                file=sys.stderr,
            )
            return 2
        if tenant.is_demo:
            print(
                "error: the demo tenant is fictional; there is nothing to collect.", file=sys.stderr
            )
            return 2
        try:
            if args.device_code:
                provider = device_code_token_provider(
                    tenant=tenant.tenant_guid, client_id=client_id
                )
            else:
                certificate = args.certificate or settings.graph_certificate
                if certificate is None:
                    print(
                        "error: pass --certificate PATH (a PEM with the private key and "
                        "certificate) or --device-code. Client secrets are not supported.",
                        file=sys.stderr,
                    )
                    return 2
                provider = certificate_token_provider(
                    tenant=tenant.tenant_guid, client_id=client_id, certificate=Path(certificate)
                )
            with GraphClient(provider) as client:
                raw = collect(client, tenant_guid=tenant.tenant_guid)
        except (SignInProblem, GraphError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        if args.save:
            Path(args.save).write_text(json.dumps(raw, indent=1), encoding="utf-8")
            print(f"Saved the raw snapshot (not redacted) to {args.save}.")
        try:
            outcome = store_snapshot(
                session, tenant=tenant, raw=raw, data_dir=settings.data_dir, actor="owner via CLI"
            )
        except SnapshotRefused as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        _print_snapshot(outcome)
        _alert_after(session, tenant)
    return 0


def _cmd_import_identity(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.identity_store import SnapshotRefused, load_raw, store_snapshot

    path = Path(args.path)
    if not path.is_file():
        print(f"error: {path} is not a file.", file=sys.stderr)
        return 2
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
            outcome = store_snapshot(
                session,
                tenant=tenant,
                raw=load_raw(path.read_bytes()),
                data_dir=get_settings().data_dir,
                actor="owner via CLI",
            )
        except (NotFound, SnapshotRefused) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        _print_snapshot(outcome)
        _alert_after(session, tenant)
    return 0


def _cmd_collect_tcm(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.graph_auth import (
        SignInProblem,
        certificate_token_provider,
        device_code_token_provider,
    )
    from adjudicator.graph_client import GraphClient, GraphError
    from adjudicator.importer import ImportRefused, import_run
    from adjudicator.parsers import ParseError
    from adjudicator.tcm_collect import PERMISSION, collect

    settings = get_settings()
    client_id = args.client_id or settings.graph_client_id
    if not client_id:
        print(
            "error: no app (client) ID. Pass --client-id or set ADJ_GRAPH_CLIENT_ID "
            "(see docs/tcm.md).",
            file=sys.stderr,
        )
        return 2
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        if not tenant.tenant_guid:
            print(
                f"error: {tenant.display_name} has no Microsoft tenant ID yet. Import a Maester "
                "or ScubaGear run for it first, so the tenant ID is known.",
                file=sys.stderr,
            )
            return 2
        if tenant.is_demo:
            print(
                "error: the demo tenant is fictional; there is nothing to collect.", file=sys.stderr
            )
            return 2
        try:
            if args.device_code:
                provider = device_code_token_provider(
                    tenant=tenant.tenant_guid,
                    client_id=client_id,
                    scopes=(f"https://graph.microsoft.com/{PERMISSION}",),
                )
            else:
                certificate = args.certificate or settings.graph_certificate
                if certificate is None:
                    print(
                        "error: pass --certificate PATH (a PEM with the private key and "
                        "certificate) or --device-code. Client secrets are not supported.",
                        file=sys.stderr,
                    )
                    return 2
                provider = certificate_token_provider(
                    tenant=tenant.tenant_guid, client_id=client_id, certificate=Path(certificate)
                )
            with GraphClient(provider) as client:
                raw = collect(client, tenant_guid=tenant.tenant_guid)
        except (SignInProblem, GraphError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        data = json.dumps(raw, indent=1).encode("utf-8")
        if args.save:
            Path(args.save).write_bytes(data)
            print(f"Saved the raw TCM collection (not redacted) to {args.save}.")
        try:
            outcome = import_run(
                session,
                tool="tcm",
                data=data,
                data_dir=settings.data_dir,
                tenant_id=tenant.id,
                actor="owner via CLI",
            )
        except (ParseError, ImportRefused) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        for item in raw.get("missing") or []:
            print(f"missing  {item.get('section')}: {item.get('reason')}", file=sys.stderr)
        print(outcome.message)
        _alert_after(session, tenant)
    return 0


def _alert_after(session: Any, tenant: Any) -> None:
    from adjudicator.alerts_store import dispatch_quietly

    dispatch_quietly(session, tenant, get_settings().public_url)


def _cmd_identity_whois(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.identity_store import whois

    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
        except NotFound as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        matches = whois(session, get_settings().data_dir, tenant, args.token)
    if not matches:
        print(f"No one in the newest snapshot matches {args.token}.")
        return 1
    print("Local lookup only: this name is never shown in the app or sent anywhere.")
    for match in matches:
        print("  " + "  ".join(f"{k}: {v}" for k, v in match.items()))
    return 0


def _find_campaign(session: Any, tenant: Any, value: str) -> Any:
    """An access review by id or exact name."""
    import uuid

    from sqlalchemy import select

    from adjudicator.dockets import NotFound
    from adjudicator.models import ReviewCampaign

    query = select(ReviewCampaign).where(ReviewCampaign.tenant_id == tenant.id)
    try:
        found = session.scalar(query.where(ReviewCampaign.id == uuid.UUID(value)))
    except ValueError:
        matches = list(session.scalars(query.where(ReviewCampaign.name == value)))
        found = matches[0] if len(matches) == 1 else None
    if found is None:
        raise NotFound(f"No access review in {tenant.display_name} matches {value!r}.")
    return found


def _print_plan(planned: Any) -> None:
    from adjudicator.remediation import ACTION_LABELS

    for number, p in enumerate(planned, start=1):
        what = f"{p.item.principal_label} | {p.item.resource_name} ({p.item.assignment_type})"
        if p.runnable and p.target:
            print(f"  [{number}] {ACTION_LABELS[p.target.action]}: {what}")
        elif p.gone:
            print(f"  [{number}] Already gone: {what}")
        else:
            print(f"  [{number}] Not included: {what}. {p.blocked}")


def _remediation_sign_in(args: argparse.Namespace, tenant: Any) -> Any:
    """A token provider for the separate, write-capable remediation app."""
    from adjudicator.graph_auth import certificate_token_provider, device_code_token_provider
    from adjudicator.remediation import PERMISSIONS
    from adjudicator.remediation_execute import ExecutionRefused

    settings = get_settings()
    client_id = args.client_id or settings.remediation_client_id
    if not client_id:
        raise ExecutionRefused(
            "No remediation app (client) ID. Pass --client-id or set ADJ_REMEDIATION_CLIENT_ID "
            "(see docs/graph-permissions.md)."
        )
    if settings.graph_client_id and client_id == settings.graph_client_id:
        raise ExecutionRefused(
            "That is the read-only snapshot app. Remediation needs its own app registration."
        )
    if not tenant.tenant_guid:
        raise ExecutionRefused(f"{tenant.display_name} has no Microsoft tenant ID yet.")
    if args.device_code:
        scopes = sorted({p for perms in PERMISSIONS.values() for p in perms})
        return device_code_token_provider(
            tenant=tenant.tenant_guid,
            client_id=client_id,
            scopes=[f"https://graph.microsoft.com/{s}" for s in scopes],
        )
    certificate = args.certificate or settings.remediation_certificate
    if certificate is None:
        raise ExecutionRefused(
            "Pass --certificate PATH or --device-code for the remediation app. "
            "Client secrets are not supported."
        )
    return certificate_token_provider(
        tenant=tenant.tenant_guid, client_id=client_id, certificate=Path(certificate)
    )


def _cmd_remediate(args: argparse.Namespace) -> int:
    from adjudicator.database import get_session_factory
    from adjudicator.dockets import NotFound
    from adjudicator.graph_auth import SignInProblem
    from adjudicator.graph_client import GraphClient, GraphError
    from adjudicator.remediation_execute import FLAG_OFF, GraphWriter, dry_run, execute
    from adjudicator.remediation_store import (
        RemediationProblem,
        generate_script,
        latest_snapshot,
        make_plan,
        settle,
    )

    settings = get_settings()
    actor = "owner via CLI"
    with get_session_factory()() as session:
        try:
            tenant = _find_tenant(session, args.tenant)
            campaign = _find_campaign(session, tenant, args.campaign)
            action = args.remediate_command
            if action == "plan":
                result = make_plan(
                    session,
                    tenant=tenant,
                    campaign=campaign,
                    data_dir=settings.data_dir,
                    actor=actor,
                )
                session.commit()
                print(f"Revocations for '{campaign.name}' (latest snapshot):")
                _print_plan(result.planned)
                return 0
            if action == "script":
                text, name = generate_script(
                    session,
                    tenant=tenant,
                    campaign=campaign,
                    data_dir=settings.data_dir,
                    actor=actor,
                )
                out = Path(args.out or name)
                # A BOM so Windows PowerShell 5.1 reads the file as UTF-8.
                out.write_text(text, encoding="utf-8-sig")
                print(
                    f"Wrote {out}. It contains real object IDs: keep it private. "
                    "Run it with -WhatIf first."
                )
                return 0
            if action == "verify":
                snapshot = latest_snapshot(session, tenant)
                if snapshot is None:
                    print("error: no identity snapshot yet.", file=sys.stderr)
                    return 1
                changed = settle(
                    session,
                    tenant=tenant,
                    snapshot=snapshot,
                    data_dir=settings.data_dir,
                    actor=actor,
                )
                session.commit()
                print(f"Checked against the latest snapshot: {changed} revocation(s) changed.")
                return 0
            if not settings.enable_remediation:
                print(f"error: {FLAG_OFF}", file=sys.stderr)
                return 2
            provider = _remediation_sign_in(args, tenant)
            access_token = provider()
            with GraphClient(provider) as reader:
                if action == "dry-run":
                    plan, lines, problems = dry_run(
                        session,
                        tenant=tenant,
                        campaign=campaign,
                        data_dir=settings.data_dir,
                        access_token=access_token,
                        reader=reader,
                        enabled=settings.enable_remediation,
                        actor=actor,
                    )
                    print(f"Dry run for '{campaign.name}'. Nothing was changed.")
                    for line in lines:
                        print("  " + line)
                    for problem in problems:
                        print(f"  Problem: {problem}")
                    if problems:
                        return 1
                    print(
                        f"To carry out {len(plan.runnable)} revocation(s): adj remediate execute "
                        f"{args.campaign!r} --confirm-domain {tenant.primary_domain}"
                    )
                    return 0
                writer = GraphWriter(provider)
                try:
                    outcome = execute(
                        session,
                        tenant=tenant,
                        campaign=campaign,
                        data_dir=settings.data_dir,
                        access_token=access_token,
                        reader=reader,
                        writer=writer,
                        enabled=settings.enable_remediation,
                        confirm_domain=args.confirm_domain or "",
                        actor=actor,
                    )
                finally:
                    writer.close()
            for line in outcome.lines:
                print("  " + line)
            if outcome.failed:
                print("Stopped at the first unexpected error.")
                print("Not attempted: " + ("; ".join(outcome.not_attempted) or "none") + ".")
                return 1
            print(
                f"Done: {len(outcome.done)}; already gone: {len(outcome.already_gone)}. "
                "Take a new identity snapshot to verify."
            )
            return 0
        except (NotFound, RemediationProblem, SignInProblem, GraphError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 1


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
    serve.add_argument(
        "--published-on-loopback",
        action="store_true",
        help="Listening on all interfaces inside a container whose port is published on "
        "127.0.0.1 only (the Docker image uses this).",
    )
    serve.set_defaults(handler=_cmd_serve)

    owner = commands.add_parser("owner", help="The local owner account (for sign-in).")
    owner_commands = owner.add_subparsers(dest="owner_command", required=True, metavar="ACTION")
    set_password = owner_commands.add_parser(
        "set-password",
        help="Create the owner or change its password (signs out every session).",
    )
    set_password.add_argument("--username", default="owner")
    set_password.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the password from the first line of standard input instead of prompting.",
    )
    set_password.set_defaults(handler=_cmd_owner_set_password)

    alerts = commands.add_parser("alerts", help="Alerts to webhooks and Microsoft Teams.")
    alert_commands = alerts.add_subparsers(dest="alerts_command", required=True, metavar="ACTION")
    alerts_run = alert_commands.add_parser(
        "run", help="Send each channel the alerts it hasn't had yet (schedule it daily)."
    )
    alerts_run.add_argument("--tenant", help="Tenant name, domain or ID (if more than one).")
    alerts_run.add_argument(
        "--dry-run", action="store_true", help="Show what would be sent; send nothing."
    )
    alerts_run.set_defaults(handler=_cmd_alerts_run)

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
    import_oscal = catalog_commands.add_parser(
        "import-oscal",
        help="Import a framework from an OSCAL catalog (and optionally a profile/baseline).",
    )
    import_oscal.add_argument("catalog", metavar="CATALOG", help="An OSCAL catalog (.json).")
    import_oscal.add_argument(
        "--key", required=True, help="Framework key to create, e.g. nist-800-53-r5-moderate."
    )
    import_oscal.add_argument(
        "--profile", help="An OSCAL profile (.json) selecting controls, e.g. a baseline."
    )
    import_oscal.add_argument("--name", help="Display name. Default: the document's title.")
    import_oscal.add_argument(
        "--licence",
        default="Imported from OSCAL by the owner",
        help="Licence note shown with the framework.",
    )
    import_oscal.add_argument("--source", help="Where the catalog came from (a URL).")
    import_oscal.set_defaults(handler=_cmd_catalog_import_oscal)
    import_crosswalk = catalog_commands.add_parser(
        "import-crosswalk",
        help="Import an OSCAL mapping collection between two frameworks; derives mappings.",
    )
    import_crosswalk.add_argument("mapping", metavar="MAPPING", help="An OSCAL mapping (.json).")
    import_crosswalk.add_argument("--source", required=True, help="Source framework key.")
    import_crosswalk.add_argument("--target", required=True, help="Target framework key.")
    import_crosswalk.add_argument(
        "--source-catalog", help="The source OSCAL catalog, to translate OSCAL control ids."
    )
    import_crosswalk.add_argument(
        "--target-catalog", help="The target OSCAL catalog, to translate OSCAL control ids."
    )
    import_crosswalk.set_defaults(handler=_cmd_catalog_import_crosswalk)
    catalog_commands.add_parser(
        "derive", help="Recompute mappings derived from crosswalks."
    ).set_defaults(handler=_cmd_catalog_derive)

    importer = commands.add_parser("import", help="Import tool output (a file or a folder).")
    import_tools = importer.add_subparsers(dest="tool", required=True, metavar="TOOL")
    for tool, label in (
        ("scubagear", "ScubaGear ScubaResults_*.json"),
        ("maester", "Maester TestResults-*.json"),
        ("prowler", "Prowler *.ocsf.json (prowler m365 -M json-ocsf)"),
    ):
        tool_parser = import_tools.add_parser(tool, help=f"Import {label} files.")
        tool_parser.add_argument(
            "path", metavar="PATH", help="A results file, or a folder to search."
        )
        tool_parser.add_argument("--tenant", help="Tenant id. Default: detect from the file.")
        tool_parser.set_defaults(handler=_cmd_import)
    identity_import = import_tools.add_parser(
        "identity", help="Store a raw identity snapshot saved by `adj collect identity --save`."
    )
    identity_import.add_argument("path", metavar="PATH", help="The raw snapshot JSON file.")
    identity_import.add_argument("--tenant", help="Tenant id or primary domain.")
    identity_import.set_defaults(handler=_cmd_import_identity)

    collect_parser = commands.add_parser(
        "collect", help="Collect from Microsoft Graph (read-only)."
    )
    collect_commands = collect_parser.add_subparsers(
        dest="collect_command", required=True, metavar="WHAT"
    )
    identity = collect_commands.add_parser(
        "identity",
        help="Take an identity snapshot: users, guests, roles, groups and apps.",
        description="Read-only. Certificate sign-in (app registration) or device code "
        "(your own account). See docs/graph-permissions.md.",
    )
    identity.add_argument("--tenant", help="Tenant id or primary domain. Default: the only one.")
    identity.add_argument("--client-id", help="App (client) ID. Default: ADJ_GRAPH_CLIENT_ID.")
    sign_in = identity.add_mutually_exclusive_group()
    sign_in.add_argument(
        "--certificate",
        help="PEM with private key and certificate. Default: ADJ_GRAPH_CERTIFICATE.",
    )
    sign_in.add_argument(
        "--device-code", action="store_true", help="Sign in with your own account in a browser."
    )
    identity.add_argument("--save", help="Also save the raw snapshot (NOT redacted) to this file.")
    identity.set_defaults(handler=_cmd_collect_identity)
    ca_collect = collect_commands.add_parser(
        "ca",
        help="Collect Conditional Access policies and named locations (read-only).",
        description="Read-only (Policy.Read.All). Stored resolved and redacted; each change "
        "is shown in plain English. See docs/conditional-access.md.",
    )
    ca_collect.add_argument("--tenant", help="Tenant id or primary domain. Default: the only one.")
    ca_collect.add_argument("--client-id", help="App (client) ID. Default: ADJ_GRAPH_CLIENT_ID.")
    ca_sign_in = ca_collect.add_mutually_exclusive_group()
    ca_sign_in.add_argument(
        "--certificate",
        help="PEM with private key and certificate. Default: ADJ_GRAPH_CERTIFICATE.",
    )
    ca_sign_in.add_argument(
        "--device-code", action="store_true", help="Sign in with your own account in a browser."
    )
    ca_collect.add_argument("--save", help="Also save the raw collection (NOT redacted) here.")
    ca_collect.set_defaults(handler=_cmd_collect_ca)
    auth_methods = collect_commands.add_parser(
        "auth-methods",
        help="Collect the authentication methods policy (read-only).",
        description="Read-only (Policy.Read.AuthenticationMethod). See docs/posture.md.",
    )
    auth_methods.add_argument(
        "--tenant", help="Tenant id or primary domain. Default: the only one."
    )
    auth_methods.add_argument("--client-id", help="App (client) ID. Default: ADJ_GRAPH_CLIENT_ID.")
    auth_methods_sign_in = auth_methods.add_mutually_exclusive_group()
    auth_methods_sign_in.add_argument("--certificate", help="PEM with private key and certificate.")
    auth_methods_sign_in.add_argument(
        "--device-code", action="store_true", help="Sign in with your own account in a browser."
    )
    auth_methods.add_argument("--save", help="Also save the raw collection (NOT redacted) here.")
    auth_methods.set_defaults(handler=_cmd_collect_auth_methods)
    secure_score = collect_commands.add_parser(
        "secure-score",
        help="Collect Microsoft Secure Score history (read-only; Microsoft keeps 90 days).",
        description="Read-only (SecurityEvents.Read.All). See docs/posture.md.",
    )
    secure_score.add_argument(
        "--tenant", help="Tenant id or primary domain. Default: the only one."
    )
    secure_score.add_argument("--client-id", help="App (client) ID. Default: ADJ_GRAPH_CLIENT_ID.")
    secure_score_sign_in = secure_score.add_mutually_exclusive_group()
    secure_score_sign_in.add_argument("--certificate", help="PEM with private key and certificate.")
    secure_score_sign_in.add_argument(
        "--device-code", action="store_true", help="Sign in with your own account in a browser."
    )
    secure_score.add_argument("--save", help="Also save the raw collection (NOT redacted) here.")
    secure_score.set_defaults(handler=_cmd_collect_secure_score)
    tcm_collect = collect_commands.add_parser(
        "tcm",
        help="Collect Microsoft TCM monitors, baselines and configuration drifts.",
        description="Read-only (ConfigurationMonitoring.Read.All). Keeps drifts after "
        "Microsoft deletes them. See docs/tcm.md.",
    )
    tcm_collect.add_argument("--tenant", help="Tenant id or primary domain. Default: the only one.")
    tcm_collect.add_argument("--client-id", help="App (client) ID. Default: ADJ_GRAPH_CLIENT_ID.")
    tcm_sign_in = tcm_collect.add_mutually_exclusive_group()
    tcm_sign_in.add_argument(
        "--certificate",
        help="PEM with private key and certificate. Default: ADJ_GRAPH_CERTIFICATE.",
    )
    tcm_sign_in.add_argument(
        "--device-code", action="store_true", help="Sign in with your own account in a browser."
    )
    tcm_collect.add_argument("--save", help="Also save the raw collection (NOT redacted) here.")
    tcm_collect.set_defaults(handler=_cmd_collect_tcm)

    identity_tools = commands.add_parser("identity", help="Identity snapshots (local tools).")
    identity_commands = identity_tools.add_subparsers(
        dest="identity_command", required=True, metavar="ACTION"
    )
    whois_parser = identity_commands.add_parser(
        "whois", help="Show who a token like user-3f9a... is. Local only, never in the app."
    )
    whois_parser.add_argument("token", help="A user-, name- or id- token from the app.")
    whois_parser.add_argument("--tenant", help="Tenant id or primary domain.")
    whois_parser.set_defaults(handler=_cmd_identity_whois)

    ledger = commands.add_parser("ledger", help="The evidence ledger.")
    ledger_commands = ledger.add_subparsers(dest="ledger_command", required=True, metavar="ACTION")
    verify = ledger_commands.add_parser(
        "verify", help="Re-walk the hash chain and check every signature and artifact hash."
    )
    verify.add_argument(
        "--skip-artifacts", action="store_true", help="Don't re-hash artifact files on disk."
    )
    verify.set_defaults(handler=_cmd_ledger_verify)
    ledger_commands.add_parser(
        "key", help="Print the ledger's public key and key ID (to give to auditors)."
    ).set_defaults(handler=_cmd_ledger_key)
    ledger_commands.add_parser(
        "checkpoint", help="Append a signed Merkle tree head over every entry so far."
    ).set_defaults(handler=_cmd_ledger_checkpoint)
    proof = ledger_commands.add_parser(
        "proof", help="Print an inclusion proof for one entry (JSON), checked before printing."
    )
    proof.add_argument("seq", type=int, help="The entry's sequence number.")
    proof.add_argument(
        "--checkpoint", type=int, help="A checkpoint entry (default: the latest that covers it)."
    )
    proof.set_defaults(handler=_cmd_ledger_proof)
    stamp = ledger_commands.add_parser(
        "timestamp",
        help="Get an RFC 3161 timestamp on the latest checkpoint (opt-in: ADJ_TSA_URL).",
    )
    stamp.add_argument("--checkpoint", type=int, help="A checkpoint entry (default: the latest).")
    stamp.set_defaults(handler=_cmd_ledger_timestamp)
    ledger_commands.add_parser(
        "verify-timestamps", help="Re-verify every stored timestamp token offline."
    ).set_defaults(handler=_cmd_ledger_verify_timestamps)

    export = commands.add_parser("export", help="Export evidence.")
    export_commands = export.add_subparsers(dest="export_command", required=True, metavar="WHAT")
    writ = export_commands.add_parser(
        "writ", help="Export a signed writ (evidence pack) for one framework and period."
    )
    writ.add_argument("--tenant", help="Tenant id or primary domain. Default: the only tenant.")
    writ.add_argument("--framework", required=True, help="Framework key, e.g. nist-csf-2.")
    writ.add_argument("--from", dest="period_from", required=True, help="First day, YYYY-MM-DD.")
    writ.add_argument("--to", dest="period_to", required=True, help="Last day, YYYY-MM-DD.")
    writ.add_argument("--out", help="Output file or folder. Default: the current folder.")
    writ.add_argument(
        "--include-raw",
        action="store_true",
        help="Also include raw tool output (NOT redacted). Off by default.",
    )
    writ.set_defaults(handler=_cmd_export_writ)

    oscal = export_commands.add_parser(
        "oscal",
        help="Export OSCAL 1.2.3 Assessment Results or a POA&M for one framework and period.",
    )
    oscal.add_argument("--tenant", help="Tenant id or primary domain. Default: the only tenant.")
    oscal.add_argument("--framework", required=True, help="Framework key, e.g. nist-csf-2.")
    oscal.add_argument("--from", dest="period_from", required=True, help="First day, YYYY-MM-DD.")
    oscal.add_argument("--to", dest="period_to", required=True, help="Last day, YYYY-MM-DD.")
    oscal.add_argument(
        "--kind",
        choices=("assessment-results", "poam"),
        default="assessment-results",
        help="Which OSCAL model. Default: assessment-results.",
    )
    oscal.add_argument("--out", help="Output file or folder. Default: the current folder.")
    oscal.set_defaults(handler=_cmd_export_oscal)

    requests = commands.add_parser("requests", help="Auditors' evidence request lists.")
    requests_commands = requests.add_subparsers(
        dest="requests_command", required=True, metavar="ACTION"
    )
    requests_import = requests_commands.add_parser(
        "import", help="Import an auditor's request list (.csv or .xlsx)."
    )
    requests_import.add_argument("file", metavar="FILE")
    requests_import.add_argument("--title", required=True, help="The audit's name.")
    requests_import.add_argument("--tenant", help="Tenant id or primary domain.")
    requests_import.add_argument("--auditor", help="Who sent it (stored redacted).")
    requests_import.add_argument(
        "--framework", help="Framework the list refers to (helps match numeric control IDs)."
    )
    requests_import.set_defaults(handler=_cmd_requests_import)
    requests_show = requests_commands.add_parser("show", help="Each request's status.")
    requests_show.add_argument("list_id", metavar="LIST_ID")
    requests_show.set_defaults(handler=_cmd_requests_show)
    requests_export = requests_commands.add_parser("export", help="Export the answered list.")
    requests_export.add_argument("list_id", metavar="LIST_ID")
    requests_export.add_argument("--format", choices=("csv", "xlsx"), default="xlsx")
    requests_export.add_argument("--out", help="Output file.")
    requests_export.set_defaults(handler=_cmd_requests_export)

    ca_cmd = commands.add_parser(
        "ca", help="Conditional Access snapshots (docs/conditional-access.md)."
    )
    ca_commands = ca_cmd.add_subparsers(dest="ca_command", required=True, metavar="ACTION")
    ca_import = ca_commands.add_parser(
        "import", help="Store a collection saved by adj collect ca --save."
    )
    ca_import.add_argument("file", metavar="FILE")
    ca_import.add_argument(
        "--tenant", help="Tenant id or primary domain. Default: the only tenant."
    )
    ca_import.set_defaults(handler=_cmd_ca_import)
    ca_show = ca_commands.add_parser("show", help="The latest policies, in plain English.")
    ca_show.add_argument("--tenant", help="Tenant id or primary domain. Default: the only tenant.")
    ca_show.set_defaults(handler=_cmd_ca_show)

    posture_cmd = commands.add_parser(
        "posture", help="Authentication methods and Secure Score (docs/posture.md)."
    )
    posture_commands = posture_cmd.add_subparsers(
        dest="posture_command", required=True, metavar="ACTION"
    )
    posture_import = posture_commands.add_parser(
        "import", help="Store a collection saved by adj collect auth-methods|secure-score --save."
    )
    posture_import.add_argument("file", metavar="FILE")
    posture_import.add_argument(
        "--tenant", help="Tenant id or primary domain. Default: the only tenant."
    )
    posture_import.set_defaults(handler=_cmd_posture_import)

    checks_cmd = commands.add_parser("checks", help="Custom checks as data (docs/checks.md).")
    checks_commands = checks_cmd.add_subparsers(
        dest="checks_command", required=True, metavar="ACTION"
    )
    checks_commands.add_parser("list", help="List the loaded checks and their rules.").set_defaults(
        handler=_cmd_checks_list
    )
    checks_test = checks_commands.add_parser("test", help="Run every check's cases.")
    checks_test.add_argument(
        "--checks", action="append", help="A folder of check files (repeatable)."
    )
    checks_test.set_defaults(handler=_cmd_checks_test)
    checks_run = checks_commands.add_parser(
        "run", help="Evaluate the checks on the latest identity snapshot and import the results."
    )
    checks_run.add_argument(
        "--tenant", help="Tenant id or primary domain. Default: the only tenant."
    )
    checks_run.set_defaults(handler=_cmd_checks_run)

    sod = commands.add_parser("sod", help="Separation-of-duties rules.")
    sod_commands = sod.add_subparsers(dest="sod_command", required=True, metavar="ACTION")
    sod_commands.add_parser("list", help="List the loaded rules.").set_defaults(
        handler=_cmd_sod_list
    )
    sod_test = sod_commands.add_parser(
        "test", help="Check each rule's expect block against its fictional fixture."
    )
    sod_test.add_argument(
        "--rules", action="append", help="A folder of rule files (repeatable). Default: loaded."
    )
    sod_test.add_argument("--fixtures", help="Fixtures folder. Default: the repo's fixtures/.")
    sod_test.set_defaults(handler=_cmd_sod_test)

    documents_cmd = commands.add_parser(
        "documents", help="Policy documents with review cadences (docs/documents.md)."
    )
    documents_commands = documents_cmd.add_subparsers(
        dest="documents_command", required=True, metavar="ACTION"
    )
    documents_list = documents_commands.add_parser("list", help="List documents, overdue first.")
    documents_list.add_argument("--tenant", help="Tenant id or primary domain.")
    documents_list.add_argument(
        "--fail-on-overdue", action="store_true", help="Exit 1 when a review is overdue."
    )
    documents_list.set_defaults(handler=_cmd_documents_list)
    documents_review = documents_commands.add_parser("review", help="Record a review (ledgered).")
    documents_review.add_argument("--tenant", help="Tenant id or primary domain.")
    documents_review.add_argument("--title", required=True, help="The document's title.")
    documents_review.add_argument("--reviewer", required=True, help="Who reviewed it.")
    documents_review.add_argument("--version", required=True, help="The version reviewed.")
    documents_review.add_argument("--note", help="What changed, in a line.")
    documents_review.set_defaults(handler=_cmd_documents_review)

    policy = commands.add_parser(
        "policy", help="Evidence as code: a reviewed policy repository (docs/policy-repository.md)."
    )
    policy_commands = policy.add_subparsers(dest="policy_command", required=True, metavar="ACTION")
    policy_export = policy_commands.add_parser(
        "export", help="Write the current mappings, exceptions, freshness and rules as files."
    )
    policy_export.add_argument("--repo", required=True, help="Folder to write (a Git clone).")
    policy_export.add_argument("--tenant", help="Tenant id or primary domain.")
    policy_export.add_argument("--force", action="store_true", help="Overwrite policy files.")
    policy_export.set_defaults(handler=_cmd_policy_export)
    policy_plan = policy_commands.add_parser("plan", help="Show what a sync would change.")
    policy_plan.add_argument("--repo", required=True, help="The policy repository folder.")
    policy_plan.set_defaults(handler=_cmd_policy_plan)
    policy_sync = policy_commands.add_parser(
        "sync", help="Apply the repository at its current commit (ledgered)."
    )
    policy_sync.add_argument("--repo", required=True, help="The policy repository folder.")
    policy_sync.set_defaults(handler=_cmd_policy_sync)
    policy_drift = policy_commands.add_parser(
        "drift", help="Changes made in Adjudicator since the last sync."
    )
    policy_drift.add_argument("--tenant", help="Tenant id or primary domain.")
    policy_drift.add_argument(
        "--fail-on-drift", action="store_true", help="Exit 1 when there is drift (for CI)."
    )
    policy_drift.set_defaults(handler=_cmd_policy_drift)

    verify_writ = commands.add_parser("verify", help="Verify a writ (evidence pack) offline.")
    verify_writ.add_argument("writ", type=Path, help="The writ .zip file.")
    verify_writ.add_argument("--key-id", help="The signing key ID you expect.")
    verify_writ.set_defaults(handler=_cmd_verify)

    remediate = commands.add_parser(
        "remediate",
        help="Excommunication: carry out approved revocations from a completed access review.",
        description="By default Adjudicator only generates a PowerShell script for you to run. "
        "Direct execution needs ADJ_ENABLE_REMEDIATION=1 and a separate app registration. "
        "See docs/remediation.md.",
    )
    remediate_commands = remediate.add_subparsers(
        dest="remediate_command", required=True, metavar="ACTION"
    )
    remediate_help = {
        "plan": "Show what would be revoked, with guardrails applied. Changes nothing.",
        "script": "Write the PowerShell script (Microsoft Graph PowerShell SDK, -WhatIf).",
        "verify": "Check revocations against the latest identity snapshot.",
        "dry-run": "Direct execution, step 1: check everything live. Changes nothing.",
        "execute": "Direct execution, step 2: carry out the dry-run plan.",
    }
    for name, text in remediate_help.items():
        sub = remediate_commands.add_parser(name, help=text, description=text)
        sub.add_argument("campaign", help="The access review's id or exact name.")
        sub.add_argument("--tenant", help="Tenant id or primary domain. Default: the only one.")
        if name == "script":
            sub.add_argument("--out", help="Where to write the script.")
        if name in ("dry-run", "execute"):
            sub.add_argument(
                "--client-id",
                help="Remediation app (client) ID. Default: ADJ_REMEDIATION_CLIENT_ID.",
            )
            auth = sub.add_mutually_exclusive_group()
            auth.add_argument(
                "--certificate",
                help="PEM for the remediation app. Default: ADJ_REMEDIATION_CERTIFICATE.",
            )
            auth.add_argument(
                "--device-code", action="store_true", help="Sign in with your own account."
            )
        if name == "execute":
            sub.add_argument(
                "--confirm-domain",
                required=True,
                help="Type the tenant's primary domain to confirm.",
            )
        sub.set_defaults(handler=_cmd_remediate)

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
