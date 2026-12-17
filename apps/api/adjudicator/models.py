"""Domain model (BUILD_PLAN.md §4). Enumerations are stored as checked strings so
the schema is identical on SQLite and PostgreSQL."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, date, datetime
from typing import Any, Final

from sqlalchemy import (
    DDL,
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Dialect,
    ForeignKey,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from adjudicator.database import Base

TOOLS: Final = ("scubagear", "maester", "prowler", "tcm", "checks", "manual")
OUTCOMES: Final = ("pass", "fail", "warn", "manual", "skipped", "error", "not_applicable")
RESULT_OVERRIDES: Final = ("omitted", "incorrect")
EVIDENCE_KINDS: Final = ("check_result", "document", "screenshot", "note", "access_review")
MAPPING_ORIGINS: Final = ("curated", "ai_suggested", "owner", "derived")
MAPPING_STATUSES: Final = ("pending", "approved", "rejected")
RULING_DECISIONS: Final = ("effective", "ineffective", "not_applicable")
SNAPSHOT_COMPLETENESS: Final = ("complete", "partial")
PRINCIPAL_KINDS: Final = ("member", "guest", "service_principal", "group")
RESOURCE_KINDS: Final = ("directory_role", "group", "app_role", "oauth_scope")
ASSIGNMENT_TYPES: Final = (
    "active",
    "eligible",
    "member",
    "owner",
    "app_permission",
    "delegated_grant",
)
# Overdue is computed (open and past due), never stored; see ADR 0013.
CAMPAIGN_STATUSES: Final = ("open", "completed")
REVIEW_DECISIONS: Final = ("keep", "revoke", "needs_info")
ITEM_GROUPS: Final = ("privileged_roles", "other_roles", "guests", "app_permissions", "groups")
REMEDIATION_STATES: Final = ("planned", "executed", "verified", "not_observed", "failed", "blocked")
REMEDIATION_MODES: Final = ("script", "direct")
INGEST_SCOPES: Final = ("runs:write",)
ALERT_CHANNEL_KINDS: Final = ("generic", "teams")
ALERT_DELIVERY_STATUSES: Final = ("sent", "failed", "test")

DEFAULT_CONTROL_FRESHNESS_DAYS: Final = 7
DEFAULT_RULING_FRESHNESS_DAYS: Final = 90
MAX_EXCEPTION_DAYS: Final = 365


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend (SQLite drops the offset)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Naive datetimes are not stored; pass an aware UTC datetime.")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


ENUM_LENGTH: Final = 32


def _one_of(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    """A named CHECK constraint restricting ``column`` to ``values`` (NULL allowed)."""
    allowed = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=name)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    display_name: Mapped[str] = mapped_column(String(200))
    tenant_guid: Mapped[str | None] = mapped_column(String(36), unique=True)
    primary_domain: Mapped[str] = mapped_column(String(253))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    # Per-tenant salt for redaction tokens. Never returned by the API or exported.
    redaction_salt: Mapped[str] = mapped_column(String(64), default=lambda: secrets.token_hex(32))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    runs: Mapped[list[CollectionRun]] = relationship(back_populates="tenant")


class Artifact(Base):
    """A raw file, content-addressed. Never rendered in the UI."""

    __tablename__ = "artifacts"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    media_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    storage_path: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        CheckConstraint("size >= 0", name="artifact_size_non_negative"),
        CheckConstraint("length(sha256) = 64", name="artifact_sha256_length"),
    )


class CollectionRun(Base):
    __tablename__ = "collection_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    tool: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    tool_version: Mapped[str] = mapped_column(String(50))
    executed_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    artifact_sha256: Mapped[str] = mapped_column(ForeignKey("artifacts.sha256"))
    parser_version: Mapped[str] = mapped_column(String(50))

    tenant: Mapped[Tenant] = relationship(back_populates="runs")
    artifact: Mapped[Artifact] = relationship()
    results: Mapped[list[CheckResult]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "artifact_sha256", name="uq_run_tenant_artifact"),
        _one_of("tool", TOOLS, "ck_run_tool"),
    )


class Check(Base):
    """A check definition from a tool, e.g. ``scuba:MS.AAD.1.1v1`` or ``maester:MT.1001``."""

    __tablename__ = "checks"

    check_ref: Mapped[str] = mapped_column(String(120), primary_key=True)
    tool: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    title: Mapped[str] = mapped_column(Text)
    help_url: Mapped[str | None] = mapped_column(String(500))

    __table_args__ = (_one_of("tool", TOOLS, "ck_check_tool"),)


class CheckResult(Base):
    __tablename__ = "check_results"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("collection_runs.id", ondelete="CASCADE"))
    check_ref: Mapped[str] = mapped_column(ForeignKey("checks.check_ref"), index=True)
    outcome: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    severity: Mapped[str | None] = mapped_column(String(40))
    details_redacted: Mapped[str] = mapped_column(Text, default="")
    # When the tool records an owner override (ScubaGear "Omitted" or "Incorrect
    # result"), the tool's original evaluation is kept alongside the adjusted one.
    original_outcome: Mapped[str | None] = mapped_column(String(ENUM_LENGTH))
    override: Mapped[str | None] = mapped_column(String(ENUM_LENGTH))
    override_note_redacted: Mapped[str | None] = mapped_column(Text)
    # Tool-specific metadata (Maester Tag and Block, ScubaGear Criticality...).
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    run: Mapped[CollectionRun] = relationship(back_populates="results")
    check: Mapped[Check] = relationship()

    __table_args__ = (
        UniqueConstraint("run_id", "check_ref", name="uq_result_run_check"),
        _one_of("outcome", OUTCOMES, "ck_result_outcome"),
        _one_of("original_outcome", OUTCOMES, "ck_result_original_outcome"),
        _one_of("override", RESULT_OVERRIDES, "ck_result_override"),
    )


class Framework(Base):
    __tablename__ = "frameworks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(60), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(50))
    licence: Mapped[str] = mapped_column(String(200))
    text_included: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[str | None] = mapped_column(String(500))
    # sha256 of the catalog file last synced, so a re-sync can tell what changed.
    catalog_sha256: Mapped[str | None] = mapped_column(String(64))

    controls: Mapped[list[Control]] = relationship(back_populates="framework")


class Control(Base):
    __tablename__ = "controls"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    framework_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("frameworks.id", ondelete="CASCADE"))
    ref: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(Text)
    # Null when the framework's text is licensed and not shipped.
    text: Mapped[str | None] = mapped_column(Text)
    family: Mapped[str | None] = mapped_column(String(200))
    freshness_days: Mapped[int] = mapped_column(Integer, default=DEFAULT_CONTROL_FRESHNESS_DAYS)
    # Text the owner attached from their own licensed copy (`adj catalog import-text`).
    # Local only: never committed, never sent to an AI provider, never exported
    # unless the owner opts in.
    owner_text: Mapped[str | None] = mapped_column(Text)
    owner_text_imported_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Order within the catalog (CSF lists Govern first; CIS and ISO run numerically).
    position: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    framework: Mapped[Framework] = relationship(back_populates="controls")

    __table_args__ = (
        UniqueConstraint("framework_id", "ref", name="uq_control_framework_ref"),
        CheckConstraint("freshness_days > 0", name="control_freshness_positive"),
    )


class Mapping(Base):
    """Check → control. Only ``approved`` mappings affect statuses."""

    __tablename__ = "mappings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    check_ref: Mapped[str] = mapped_column(ForeignKey("checks.check_ref"), index=True)
    control_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("controls.id", ondelete="CASCADE"))
    origin: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    status: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    rationale: Mapped[str] = mapped_column(Text, default="")
    citation_excerpt: Mapped[str | None] = mapped_column(Text)
    # For AI suggestions: "provider:model" that proposed it.
    suggested_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decision_note: Mapped[str | None] = mapped_column(Text)

    control: Mapped[Control] = relationship()
    check: Mapped[Check] = relationship()

    __table_args__ = (
        UniqueConstraint("check_ref", "control_id", name="uq_mapping_check_control"),
        _one_of("origin", MAPPING_ORIGINS, "ck_mapping_origin"),
        _one_of("status", MAPPING_STATUSES, "ck_mapping_status"),
    )


class CrosswalkPair(Base):
    """One control-to-control relationship from an imported OSCAL mapping (v3 M5)."""

    __tablename__ = "crosswalk_pairs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    crosswalk: Mapped[str] = mapped_column(String(200))
    source_control_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("controls.id", ondelete="CASCADE"), index=True
    )
    target_control_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("controls.id", ondelete="CASCADE")
    )
    # IR 8477 relationship (column "relationship"; the attribute avoids SQLAlchemy's name).
    relation: Mapped[str] = mapped_column("relationship", String(64))
    file_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    source: Mapped[Control] = relationship(foreign_keys=[source_control_id])
    target: Mapped[Control] = relationship(foreign_keys=[target_control_id])

    __table_args__ = (
        UniqueConstraint(
            "crosswalk",
            "source_control_id",
            "target_control_id",
            "relationship",
            name="uq_crosswalk_pair",
        ),
    )


class RequestList(Base):
    """An auditor's evidence request list for one tenant (v3 M6)."""

    __tablename__ = "request_lists"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    auditor_redacted: Mapped[str | None] = mapped_column(String(200))
    framework_key: Mapped[str | None] = mapped_column(String(60))
    source_file: Mapped[str] = mapped_column(String(300))
    source_sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    requests: Mapped[list[EvidenceRequest]] = relationship(
        back_populates="request_list", order_by="EvidenceRequest.position"
    )


class EvidenceRequest(Base):
    __tablename__ = "evidence_requests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    list_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("request_lists.id", ondelete="RESTRICT"))
    position: Mapped[int] = mapped_column(Integer)
    ref: Mapped[str] = mapped_column(String(80))
    text_redacted: Mapped[str] = mapped_column(Text)
    hint_redacted: Mapped[str | None] = mapped_column(Text)
    due_on: Mapped[date | None] = mapped_column(Date)

    request_list: Mapped[RequestList] = relationship(back_populates="requests")
    links: Mapped[list[RequestLink]] = relationship(
        back_populates="request", order_by="RequestLink.created_at"
    )

    __table_args__ = (UniqueConstraint("list_id", "position", name="uq_evidence_request_position"),)


class RequestLink(Base):
    """A control or document offered as the answer to one request."""

    __tablename__ = "request_links"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evidence_requests.id", ondelete="RESTRICT"), index=True
    )
    control_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("controls.id", ondelete="CASCADE")
    )
    evidence_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("evidence_items.id", ondelete="RESTRICT")
    )
    origin: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    status: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    reason: Mapped[str] = mapped_column(Text, default="")
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    request: Mapped[EvidenceRequest] = relationship(back_populates="links")
    control: Mapped[Control | None] = relationship()
    evidence: Mapped[EvidenceItem | None] = relationship()

    __table_args__ = (
        _one_of("origin", ("suggested", "owner"), "ck_request_link_origin"),
        _one_of("status", MAPPING_STATUSES, "ck_request_link_status"),
        CheckConstraint(
            "(control_id IS NULL) <> (evidence_id IS NULL)", name="ck_request_link_target"
        ),
    )


class EvidenceItem(Base):
    __tablename__ = "evidence_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    kind: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    artifact_sha256: Mapped[str | None] = mapped_column(ForeignKey("artifacts.sha256"))
    # Manual evidence is attached to one control; check-result evidence is not.
    control_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("controls.id"))
    collected_at: Mapped[datetime] = mapped_column(UTCDateTime)
    title: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (_one_of("kind", EVIDENCE_KINDS, "ck_evidence_kind"),)


class Ruling(Base):
    """An attestation. Goes stale when its evidence fingerprint changes or it expires."""

    __tablename__ = "rulings"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    control_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("controls.id", ondelete="CASCADE"))
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    decision: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    note: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200))
    evidence_fingerprint: Mapped[str] = mapped_column(String(64))
    # The evidence items behind the fingerprint, so staleness can say what changed.
    evidence_snapshot: Mapped[list[Any]] = mapped_column(JSON, default=list)
    freshness_days: Mapped[int] = mapped_column(Integer, default=DEFAULT_RULING_FRESHNESS_DAYS)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (
        CheckConstraint("freshness_days > 0", name="ruling_freshness_positive"),
        _one_of("decision", RULING_DECISIONS, "ck_ruling_decision"),
    )


class ControlException(Base):
    """A risk acceptance with an expiry. Named to avoid shadowing ``Exception``."""

    __tablename__ = "exceptions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    control_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("controls.id", ondelete="CASCADE"))
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    justification: Mapped[str] = mapped_column(Text)
    owner_name: Mapped[str] = mapped_column(String(200))
    starts_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # The exception's id in the policy repository (v5 M3); null when made in the UI.
    policy_key: Mapped[str | None] = mapped_column(String(60))


class IdentitySnapshot(Base):
    """One collection of identities and access from Microsoft Graph (tool ``graph_identity``).

    Like a CollectionRun: the raw collection is a content-addressed artifact,
    and the same artifact for the same tenant is never stored twice.
    """

    __tablename__ = "identity_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    taken_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    imported_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    completeness: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    # [{section, permission, reason}] for what couldn't be collected.
    missing_scopes: Mapped[list[Any]] = mapped_column(JSON, default=list)
    # {"signInActivity": reason, "pim": reason}: data the licence doesn't provide.
    unknowns: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    counts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    artifact_sha256: Mapped[str] = mapped_column(ForeignKey("artifacts.sha256"))
    collector_version: Mapped[str] = mapped_column(String(50))

    __table_args__ = (
        UniqueConstraint("tenant_id", "artifact_sha256", name="uq_snapshot_tenant_artifact"),
        _one_of("completeness", SNAPSHOT_COMPLETENESS, "ck_snapshot_completeness"),
    )


class Principal(Base):
    """A user, guest, group or service principal as it was in one snapshot.

    ``object_id`` is Graph's raw ID, kept for diffs and later remediation; it
    is never returned by the API. Names are stored redacted.
    """

    __tablename__ = "identity_principals"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("identity_snapshots.id", ondelete="CASCADE"), index=True
    )
    object_id: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    display_name_redacted: Mapped[str] = mapped_column(String(300))
    upn_redacted: Mapped[str | None] = mapped_column(String(64))
    enabled: Mapped[bool | None] = mapped_column(Boolean)
    created_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_sign_in: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # Why last_sign_in is empty: no licence, no permission, or none recorded.
    sign_in_unknown_reason: Mapped[str | None] = mapped_column(String(300))
    home_domain: Mapped[str | None] = mapped_column(String(253))
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        UniqueConstraint("snapshot_id", "object_id", name="uq_principal_snapshot_object"),
        _one_of("kind", PRINCIPAL_KINDS, "ck_principal_kind"),
    )


class Resource(Base):
    """Something access is granted to: a directory role, group, app role or delegated scope."""

    __tablename__ = "identity_resources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("identity_snapshots.id", ondelete="CASCADE"), index=True
    )
    resource_key: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    display_name: Mapped[str] = mapped_column(String(300))
    privileged: Mapped[bool] = mapped_column(Boolean, default=False)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    __table_args__ = (
        UniqueConstraint("snapshot_id", "resource_key", name="uq_resource_snapshot_key"),
        _one_of("kind", RESOURCE_KINDS, "ck_resource_kind"),
    )


class AccessGrant(Base):
    """One principal's access to one resource in one snapshot."""

    __tablename__ = "identity_grants"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("identity_snapshots.id", ondelete="CASCADE"), index=True
    )
    principal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("identity_principals.id", ondelete="CASCADE")
    )
    resource_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("identity_resources.id", ondelete="CASCADE")
    )
    assignment_type: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    scope: Mapped[str] = mapped_column(String(300))
    # sha256 of (principal, resource, assignment type, scope): stable across snapshots.
    grant_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    principal: Mapped[Principal] = relationship()
    resource: Mapped[Resource] = relationship()

    __table_args__ = (
        UniqueConstraint("snapshot_id", "grant_fingerprint", name="uq_grant_snapshot_fingerprint"),
        _one_of("assignment_type", ASSIGNMENT_TYPES, "ck_grant_assignment_type"),
    )


class AccessSettings(Base):
    """Per-tenant inputs to the review rules. Break-glass accounts are raw object IDs (local)."""

    __tablename__ = "access_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), primary_key=True
    )
    partner_domains: Mapped[list[Any]] = mapped_column(JSON, default=list)
    break_glass_object_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    global_admin_limit: Mapped[int] = mapped_column(Integer, default=4)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (CheckConstraint("global_admin_limit > 0", name="access_ga_limit_positive"),)


class ReviewCampaign(Base):
    """An access review (Campaign). Items are frozen from one identity snapshot."""

    __tablename__ = "review_campaigns"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    snapshot_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("identity_snapshots.id", ondelete="RESTRICT")
    )
    name: Mapped[str] = mapped_column(String(200))
    # {"groups": [...item groups], "groupKeys": [...resource keys]}
    scope: Mapped[dict[str, Any]] = mapped_column(JSON)
    # {item group: reviewer label}
    reviewers: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    due_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(ENUM_LENGTH), default="open")
    hmac_key_ref: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    report_sha256: Mapped[str | None] = mapped_column(ForeignKey("artifacts.sha256"))

    items: Mapped[list[ReviewItem]] = relationship(
        back_populates="campaign", order_by="ReviewItem.position"
    )

    __table_args__ = (_one_of("status", CAMPAIGN_STATUSES, "ck_campaign_status"),)


class ReviewItem(Base):
    """One grant to decide on. What was reviewed is frozen; the decision is the latest one.

    Every decision is also a ledger entry, so history lives in the ledger.
    """

    __tablename__ = "review_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_campaigns.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    item_group: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    reviewer_label: Mapped[str] = mapped_column(String(200))
    grant_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    # sha256 of the grant's reviewable state (enabled, kind, attributes, ...).
    state_hash: Mapped[str] = mapped_column(String(64))
    principal_object_id: Mapped[str] = mapped_column(String(64))
    principal_key: Mapped[str] = mapped_column(String(64))
    principal_label: Mapped[str] = mapped_column(String(300))
    principal_kind: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    resource_key: Mapped[str] = mapped_column(String(200))
    resource_name: Mapped[str] = mapped_column(String(300))
    privileged: Mapped[bool] = mapped_column(Boolean, default=False)
    assignment_type: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    scope: Mapped[str] = mapped_column(String(300))
    # Frozen facts shown to the reviewer: enabled, sign-in, owners, credentials.
    facts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # [{code, message, suggestion}]
    recommendations: Mapped[list[Any]] = mapped_column(JSON, default=list)
    decision: Mapped[str | None] = mapped_column(String(ENUM_LENGTH))
    justification: Mapped[str | None] = mapped_column(Text)
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    campaign: Mapped[ReviewCampaign] = relationship(back_populates="items")

    __table_args__ = (
        UniqueConstraint("campaign_id", "grant_fingerprint", name="uq_item_campaign_grant"),
        _one_of("decision", REVIEW_DECISIONS, "ck_item_decision"),
        _one_of("item_group", ITEM_GROUPS, "ck_item_group"),
    )


class Remediation(Base):
    """What became of one revoke decision (Excommunication: approved revocation).

    No raw identifiers are stored here: the assignment to remove is located
    from the latest snapshot each time a plan is made. Every state change is
    also a ledger entry.
    """

    __tablename__ = "remediations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="RESTRICT"))
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_campaigns.id", ondelete="RESTRICT"), index=True
    )
    review_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("review_items.id", ondelete="RESTRICT"), unique=True
    )
    position: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    # The change last planned (remediation.ACTION_LABELS), if one could be.
    action: Mapped[str | None] = mapped_column(String(ENUM_LENGTH))
    blocked_reason: Mapped[str | None] = mapped_column(String(300))
    # How it was carried out, once Adjudicator knows: direct execution only.
    mode: Mapped[str | None] = mapped_column(String(ENUM_LENGTH))
    error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    executed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # The snapshot that last settled it (verified or not observed), and when.
    checked_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("identity_snapshots.id", ondelete="RESTRICT")
    )
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    item: Mapped[ReviewItem] = relationship()

    __table_args__ = (
        _one_of("state", REMEDIATION_STATES, "ck_remediation_state"),
        _one_of("mode", REMEDIATION_MODES, "ck_remediation_mode"),
    )


class OwnerAccount(Base):
    """The single local owner (only used when ADJ_REQUIRE_LOGIN=1). Argon2 hash only."""

    __tablename__ = "owner_accounts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    password_changed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class OwnerSession(Base):
    """A signed-in browser. The cookie value is stored only as its SHA-256."""

    __tablename__ = "owner_sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("owner_accounts.id", ondelete="CASCADE"), index=True
    )
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    owner: Mapped[OwnerAccount] = relationship()


class IngestToken(Base):
    """A collector's upload token: one tenant, ``runs:write`` only. Argon2 hash only."""

    __tablename__ = "ingest_tokens"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    # The public part of the token, used to find the row before verifying the secret.
    lookup: Mapped[str] = mapped_column(String(16), unique=True)
    secret_hash: Mapped[str] = mapped_column(String(200))
    scope: Mapped[str] = mapped_column(String(ENUM_LENGTH), default="runs:write")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (_one_of("scope", INGEST_SCOPES, "ck_ingest_token_scope"),)


class AlertChannel(Base):
    """Where alerts go: a generic webhook or a Microsoft Teams Workflows webhook.

    The URL is a secret (Teams URLs carry a signature): it is never returned in
    full by the API, never logged and never ledgered.
    """

    __tablename__ = "alert_channels"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    url: Mapped[str] = mapped_column(Text)
    # Alert kinds this channel receives (alerts.ALERT_KINDS).
    kinds: Mapped[list[str]] = mapped_column(JSON, default=list)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (_one_of("kind", ALERT_CHANNEL_KINDS, "ck_alert_channel_kind"),)


class AlertSent(Base):
    """An alert already delivered to a channel, so it is sent once."""

    __tablename__ = "alert_sent"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("alert_channels.id", ondelete="CASCADE"), index=True
    )
    alert_key: Mapped[str] = mapped_column(String(300))
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("channel_id", "alert_key", name="uq_alert_sent"),)


class AlertDelivery(Base):
    """One attempt to post to a channel (a digest of alerts, or a test)."""

    __tablename__ = "alert_deliveries"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("alert_channels.id", ondelete="CASCADE"), index=True
    )
    attempted_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    status: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    alert_count: Mapped[int] = mapped_column(Integer, default=0)
    http_status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(300))

    __table_args__ = (_one_of("status", ALERT_DELIVERY_STATUSES, "ck_alert_delivery_status"),)


class LedgerEntry(Base):
    """Append-only, hash-chained, signed. Never updated or deleted (Phase 3 enforces it)."""

    __tablename__ = "ledger_entries"

    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tenants.id"), index=True)
    entry_type: Mapped[str] = mapped_column(String(60), index=True)
    actor: Mapped[str] = mapped_column(String(200))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON)
    payload_sha256: Mapped[str] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64), unique=True)
    entry_hash: Mapped[str] = mapped_column(String(64), unique=True)
    signature: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (CheckConstraint("seq > 0", name="ledger_seq_positive"),)


CONFIG_DRIFT_STATUSES: Final = ("active", "fixed", "gone")


class ConfigDrift(Base):
    """A configuration drift reported by Microsoft TCM, kept after Microsoft deletes it.

    One row per Microsoft drift ID per tenant, updated on each TCM collection: first and
    last seen, and when it was resolved. ``gone`` means an active drift stopped being
    reported (the monitor or its baseline changed, or Microsoft removed it).
    """

    __tablename__ = "config_drifts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    drift_uid: Mapped[str] = mapped_column(String(64))
    monitor_uid: Mapped[str] = mapped_column(String(64))
    resource_type: Mapped[str] = mapped_column(String(120))
    resource_name_redacted: Mapped[str] = mapped_column(String(300))
    instance_redacted: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    properties_redacted: Mapped[list[Any]] = mapped_column(JSON, default=list)
    first_reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    status: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("collection_runs.id"))

    __table_args__ = (
        UniqueConstraint("tenant_id", "drift_uid", name="uq_config_drift_tenant_uid"),
        _one_of("status", CONFIG_DRIFT_STATUSES, "ck_config_drift_status"),
    )


class TcmMonitor(Base):
    """A Microsoft TCM monitor as last collected, with its baseline's fingerprint."""

    __tablename__ = "tcm_monitors"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    monitor_uid: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(ENUM_LENGTH))
    baseline_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    baseline_changed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime)

    __table_args__ = (
        UniqueConstraint("tenant_id", "monitor_uid", name="uq_tcm_monitor_tenant_uid"),
    )


# Append-only at the database level too (migration 0002 creates the same
# triggers). Raw SQL that tries to change or remove a ledger row fails.
LEDGER_TRIGGERS_SQLITE: Final = (
    "CREATE TRIGGER ledger_entries_no_update BEFORE UPDATE ON ledger_entries "
    "BEGIN SELECT RAISE(ABORT, 'ledger_entries is append-only'); END",
    "CREATE TRIGGER ledger_entries_no_delete BEFORE DELETE ON ledger_entries "
    "BEGIN SELECT RAISE(ABORT, 'ledger_entries is append-only'); END",
)
LEDGER_TRIGGERS_POSTGRESQL: Final = (
    "CREATE FUNCTION ledger_entries_append_only() RETURNS trigger LANGUAGE plpgsql AS $$ "
    "BEGIN RAISE EXCEPTION 'ledger_entries is append-only'; END; $$",
    "CREATE TRIGGER ledger_entries_no_update_delete BEFORE UPDATE OR DELETE ON ledger_entries "
    "FOR EACH ROW EXECUTE FUNCTION ledger_entries_append_only()",
    "CREATE TRIGGER ledger_entries_no_truncate BEFORE TRUNCATE ON ledger_entries "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_entries_append_only()",
)
for _dialect, _statements in (
    ("sqlite", LEDGER_TRIGGERS_SQLITE),
    ("postgresql", LEDGER_TRIGGERS_POSTGRESQL),
):
    for _statement in _statements:
        _ddl = DDL(_statement)  # type: ignore[no-untyped-call]
        event.listen(LedgerEntry.__table__, "after_create", _ddl.execute_if(dialect=_dialect))


class CaSnapshot(Base):
    """A Conditional Access snapshot (v5 M1): policies resolved and redacted, as an artifact."""

    __tablename__ = "ca_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    taken_at: Mapped[datetime] = mapped_column(UTCDateTime)
    artifact_sha256: Mapped[str] = mapped_column(ForeignKey("artifacts.sha256"))
    policy_count: Mapped[int] = mapped_column(Integer)
    missing: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AuthMethodsSnapshot(Base):
    """The authentication methods policy as collected (v5 M2): resolved, redacted, an artifact."""

    __tablename__ = "auth_methods_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    taken_at: Mapped[datetime] = mapped_column(UTCDateTime)
    artifact_sha256: Mapped[str] = mapped_column(ForeignKey("artifacts.sha256"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class SecureScoreDay(Base):
    """One day of Microsoft Secure Score (v5 M2), kept after Microsoft's 90 days.

    Scores are Microsoft's doubles kept as exact text; Adjudicator never derives a status
    or a percentage from them.
    """

    __tablename__ = "secure_score_days"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    day: Mapped[str] = mapped_column(String(10))
    current_score: Mapped[str] = mapped_column(String(40))
    max_score: Mapped[str] = mapped_column(String(40))
    controls: Mapped[list[Any]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("tenant_id", "day", name="uq_secure_score_tenant_day"),)


class PolicySync(Base):
    """One ``adj policy sync`` (v5 M3): the commit applied and the state it left.

    The artifact holds the applied policy document, the commits since the previous
    sync and the changes made, so drift (changes made in the UI since) can be shown
    without the repository.
    """

    __tablename__ = "policy_syncs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    synced_at: Mapped[datetime] = mapped_column(UTCDateTime)
    commit_sha: Mapped[str] = mapped_column(String(64))
    author: Mapped[str] = mapped_column(String(200))
    committed_at: Mapped[str] = mapped_column(String(40))
    change_count: Mapped[int] = mapped_column(Integer)
    artifact_sha256: Mapped[str] = mapped_column(ForeignKey("artifacts.sha256"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PolicyDocument(Base):
    """A policy document with a review cadence (v5 M4), attached to controls as evidence.

    It has no file of its own: ``location`` says where the approved copy lives (a
    SharePoint path, a document ID). Files can still be attached to a control as evidence.
    """

    __tablename__ = "policy_documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    owner: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(500), default="")
    review_every_days: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    controls: Mapped[list[PolicyDocumentControl]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    reviews: Mapped[list[PolicyDocumentReview]] = relationship(
        back_populates="document", order_by="PolicyDocumentReview.reviewed_at"
    )

    __table_args__ = (
        UniqueConstraint("tenant_id", "title", name="uq_policy_document_title"),
        CheckConstraint("review_every_days > 0", name="policy_document_cadence_positive"),
    )


class PolicyDocumentControl(Base):
    __tablename__ = "policy_document_controls"

    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("policy_documents.id", ondelete="CASCADE"), primary_key=True
    )
    control_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("controls.id", ondelete="CASCADE"), primary_key=True
    )

    document: Mapped[PolicyDocument] = relationship(back_populates="controls")
    control: Mapped[Control] = relationship()


class PolicyDocumentReview(Base):
    """One review of a policy document: who, when, which version. Ledgered."""

    __tablename__ = "policy_document_reviews"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("policy_documents.id", ondelete="CASCADE"), index=True
    )
    reviewed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    reviewer: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(40))
    note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    document: Mapped[PolicyDocument] = relationship(back_populates="reviews")
