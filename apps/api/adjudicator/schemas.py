"""API schemas (Pydantic v2). JSON uses camelCase; Python uses snake_case.

Secrets never appear here: tenants expose no redaction salt, runs expose no
storage paths, and check results expose only redacted details.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

Tool = Literal["scubagear", "maester", "prowler", "tcm", "checks", "manual"]
Outcome = Literal["pass", "fail", "warn", "manual", "skipped", "error", "not_applicable"]
MappingOrigin = Literal["curated", "ai_suggested", "owner", "derived"]
MappingStatus = Literal["pending", "approved", "rejected"]
RulingDecision = Literal["effective", "ineffective", "not_applicable"]


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
        extra="forbid",
    )


class TenantCreate(ApiModel):
    display_name: str = Field(min_length=1, max_length=200)
    primary_domain: str = Field(min_length=3, max_length=253, pattern=r"^[a-z0-9.-]+\.[a-z]{2,}$")
    tenant_guid: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    )

    @field_validator("display_name")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A display name is required.")
        return value


class TenantRead(ApiModel):
    id: uuid.UUID
    display_name: str
    tenant_guid: str | None
    primary_domain: str
    is_demo: bool
    created_at: datetime


class RunRead(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    tool: Tool
    tool_version: str
    executed_at: datetime
    imported_at: datetime
    artifact_sha256: str
    parser_version: str


class CheckRead(ApiModel):
    check_ref: str
    tool: Tool
    title: str
    help_url: str | None


class CheckResultRead(ApiModel):
    id: uuid.UUID
    run_id: uuid.UUID
    check_ref: str
    outcome: Outcome
    severity: str | None
    details_redacted: str
    original_outcome: Outcome | None
    override: Literal["omitted", "incorrect"] | None
    override_note_redacted: str | None
    attributes: dict[str, Any]


class MappingCounts(ApiModel):
    approved: int = 0
    pending: int = 0
    rejected: int = 0


class FrameworkSummary(ApiModel):
    key: str
    name: str
    version: str
    licence: str
    source: str | None
    text_included: bool
    control_count: int
    mapped_control_count: int
    owner_text_count: int
    mappings: MappingCounts
    ai_available: bool


class ControlMappingRow(ApiModel):
    id: uuid.UUID
    check_ref: str
    check_title: str
    origin: MappingOrigin
    status: MappingStatus


class ControlRow(ApiModel):
    ref: str
    title: str
    family: str | None
    text: str | None
    text_source: Literal["catalog", "owner"] | None
    mappings: list[ControlMappingRow]


class FrameworkDetail(FrameworkSummary):
    controls: list[ControlRow]


class MappingRow(ApiModel):
    id: uuid.UUID
    check_ref: str
    check_title: str
    tool: Tool
    framework: str
    framework_name: str
    control_ref: str
    control_title: str
    origin: MappingOrigin
    status: MappingStatus
    rationale: str
    citation_excerpt: str | None
    suggested_by: str | None
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    decision_note: str | None


class MappingDecisionRequest(ApiModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)


class OwnerMappingRequest(ApiModel):
    check_ref: str = Field(max_length=120)
    framework: str = Field(max_length=60)
    control_ref: str = Field(max_length=80)
    rationale: str = Field(max_length=300)


class SuggestionRequest(ApiModel):
    check_ref: str = Field(max_length=120)
    framework: str = Field(max_length=60)
    consent: bool = False


class SuggestionResponse(ApiModel):
    created: list[MappingRow]
    already_mapped: list[str]
    message: str


class CheckRow(ApiModel):
    check_ref: str
    tool: Tool
    title: str
    approved_mappings: int


class AiStatus(ApiModel):
    enabled: bool
    provider: str
    model: str | None
    sends: str


class RulingRead(ApiModel):
    id: uuid.UUID
    control_id: uuid.UUID
    tenant_id: uuid.UUID
    decision: RulingDecision
    note: str
    author: str
    evidence_fingerprint: str
    freshness_days: int
    created_at: datetime


class ExceptionRead(ApiModel):
    id: uuid.UUID
    control_id: uuid.UUID
    tenant_id: uuid.UUID
    justification: str
    owner_name: str
    starts_at: datetime
    expires_at: datetime
    created_at: datetime


class LedgerEntryRead(ApiModel):
    seq: int
    tenant_id: uuid.UUID | None
    entry_type: str
    actor: str
    payload: dict[str, Any]
    payload_sha256: str
    prev_hash: str
    entry_hash: str
    signature: str
    created_at: datetime


class RunSummary(RunRead):
    tenant_name: str
    result_count: int
    outcome_counts: dict[Outcome, int]


class RunResultRow(CheckResultRead):
    title: str
    help_url: str | None


class RunDetail(RunSummary):
    results: list[RunResultRow]


class ImportResponse(ApiModel):
    created: bool
    tenant_created: bool
    message: str
    run: RunSummary
    # Every run from the file: several for a multi-tenant Maester report, else just ``run``.
    runs: list[RunSummary] = []


class LedgerRow(ApiModel):
    seq: int
    tenant_id: uuid.UUID | None
    tenant_name: str | None
    entry_type: str
    entry_label: str
    actor: str
    payload: dict[str, Any]
    payload_sha256: str
    prev_hash: str
    entry_hash: str
    created_at: datetime
    verified: bool
    problem: str | None


class LedgerPage(ApiModel):
    entries: list[LedgerRow]
    next_before_seq: int | None
    entry_types: dict[str, str]


class LedgerVerifyResult(ApiModel):
    ok: bool
    checked: int
    artifacts_checked: int
    head_seq: int | None
    head_hash: str | None
    broken_seq: int | None
    message: str
    public_key_id: str | None


# ------------------------------------------------------------------ dockets

ControlStatusName = Literal[
    "excepted", "failing", "conflicting", "partial", "satisfied", "no_evidence"
]
ReviewStatusName = Literal["current", "stale"]
ExceptionStateName = Literal["active", "expired", "scheduled"]


class StatusInfo(ApiModel):
    status: ControlStatusName
    label: str
    stale: bool
    reasons: list[str]
    stale_reasons: list[str]


class RulingBrief(ApiModel):
    decision: RulingDecision
    review_status: ReviewStatusName


class DocketControlRow(ApiModel):
    ref: str
    title: str
    family: str | None
    status: StatusInfo
    mapped_checks: int
    checks_with_results: int
    manual_evidence: int
    ruling: RulingBrief | None
    exception_expires_at: datetime | None


class DocketSummary(ApiModel):
    tenant_id: uuid.UUID
    tenant_name: str
    framework: str
    framework_name: str
    at: datetime
    counts: dict[str, int]
    controls: list[DocketControlRow]


class HistoryEntry(ApiModel):
    outcome: Outcome
    executed_at: datetime
    run_id: uuid.UUID


class DocketCheck(ApiModel):
    check_ref: str
    title: str
    tool: Tool
    outcome: Outcome | None
    executed_at: datetime | None
    run_id: uuid.UUID | None
    severity: str | None
    details_redacted: str | None
    original_outcome: Outcome | None
    override: str | None
    history: list[HistoryEntry]


class ManualEvidenceRow(ApiModel):
    id: uuid.UUID
    title: str
    kind: Literal["document", "screenshot", "access_review"]
    media_type: str
    size: int
    sha256: str
    collected_at: datetime


class RulingRow(ApiModel):
    id: uuid.UUID
    decision: RulingDecision
    note: str
    author: str
    created_at: datetime
    freshness_days: int
    review_status: ReviewStatusName | None = None
    review_reasons: list[str] = Field(default_factory=list)


class ExceptionRow(ApiModel):
    id: uuid.UUID
    framework: str
    framework_name: str
    control_ref: str
    control_title: str
    justification: str
    owner_name: str
    starts_at: datetime
    expires_at: datetime
    created_at: datetime
    state: ExceptionStateName


class WitnessCheck(ApiModel):
    check_ref: str
    title: str
    outcome: Outcome | None
    executed_at: datetime | None
    run_id: uuid.UUID | None
    fresh: bool
    mapped: bool
    group: str | None


class WitnessSource(ApiModel):
    tool: Tool
    label: str
    latest_at: datetime | None
    fresh: bool
    checks: list[WitnessCheck]


class DisagreementRow(ApiModel):
    group: str
    title: str
    note: str | None
    failing: list[WitnessCheck]
    passing: list[WitnessCheck]


class ControlDocketDetail(ApiModel):
    tenant_id: uuid.UUID
    tenant_name: str
    framework: str
    framework_name: str
    text_included: bool
    at: datetime
    ref: str
    title: str
    family: str | None
    text: str | None
    text_source: Literal["catalog", "owner"] | None
    freshness_days: int
    status: StatusInfo
    checks: list[DocketCheck]
    manual_evidence: list[ManualEvidenceRow]
    ruling: RulingRow | None
    earlier_rulings: list[RulingRow]
    exceptions: list[ExceptionRow]
    witnesses: list[WitnessSource] = Field(default_factory=list)
    disagreements: list[DisagreementRow] = Field(default_factory=list)


class RulingRequest(ApiModel):
    tenant_id: uuid.UUID | None = None
    decision: RulingDecision
    note: str = Field(max_length=2000)
    freshness_days: int = Field(default=90, ge=1, le=365)


class ExceptionRequest(ApiModel):
    tenant_id: uuid.UUID | None = None
    justification: str = Field(max_length=2000)
    owner_name: str = Field(max_length=200)
    expires_at: datetime


class DocketWriteResponse(ApiModel):
    message: str
    docket: ControlDocketDetail


class ExceptionsOverview(ApiModel):
    tenant_id: uuid.UUID
    at: datetime
    active: list[ExceptionRow]
    expired: list[ExceptionRow]
    scheduled: list[ExceptionRow]


# ------------------------------------------------------------------ overview and run diffs


class FrameworkPostureRow(ApiModel):
    key: str
    name: str
    text_included: bool
    control_count: int
    counts: dict[str, int]


class ToolPostureRow(ApiModel):
    tool: Literal["scubagear", "maester", "prowler", "tcm", "checks"]
    latest_run_id: uuid.UUID | None
    latest_executed_at: datetime | None
    tool_version: str | None
    outcome_counts: dict[str, int]
    window_days: int
    days_collected: int
    days_unknown: int


class DriftRow(ApiModel):
    check_ref: str
    title: str
    tool: Literal["scubagear", "maester", "prowler", "tcm", "checks"]
    before: Outcome
    after: Outcome
    regression: bool
    run_id: uuid.UUID
    executed_at: datetime
    previous_executed_at: datetime


class StaleRulingRow(ApiModel):
    framework: str
    framework_name: str
    control_ref: str
    control_title: str
    decision: RulingDecision
    reasons: list[str]


class OverviewResponse(ApiModel):
    tenant: TenantRead | None
    tenants: list[TenantRead]
    at: datetime
    window_days: int
    frameworks: list[FrameworkPostureRow]
    tools: list[ToolPostureRow]
    drift: list[DriftRow]
    stale_rulings: list[StaleRulingRow]
    exceptions: list[ExceptionRow]
    access: AccessOverview | None = None


class RunChangeRow(ApiModel):
    check_ref: str
    title: str
    kind: Literal["new_fail", "new_pass", "changed", "new_check", "removed_check"]
    before: Outcome | None
    after: Outcome | None


class RunDiffResponse(ApiModel):
    before: RunSummary
    after: RunSummary
    changes: list[RunChangeRow]
    unchanged: int
    counts: dict[str, int]


class WritExportRequest(ApiModel):
    tenant_id: uuid.UUID | None = None
    framework: str = Field(min_length=1, max_length=60)
    period_from: date
    period_to: date
    include_raw: bool = False


class WritRow(ApiModel):
    ledger_seq: int
    created_at: datetime
    actor: str
    framework: str
    framework_name: str
    period_from: date
    period_to: date
    head_seq: int
    manifest_sha256: str
    zip_sha256: str
    file_count: int
    includes_raw: bool


class WritList(ApiModel):
    tenant: TenantRead | None
    key_id: str | None
    writs: list[WritRow]


# ------------------------------------------------------------------ timelines (Phase 8)

DayStatusName = Literal[
    "satisfied", "stale", "conflicting", "partial", "failing", "excepted", "no_evidence", "unknown"
]


class TimelineDay(ApiModel):
    day: date
    status: DayStatusName
    reasons: list[str]


class TimelineCoverage(ApiModel):
    days: int
    counts: dict[str, int]
    line: str


class TimelineChange(ApiModel):
    check_ref: str
    title: str | None
    tool: str
    before: str
    after: str
    at: datetime
    run_id: uuid.UUID
    previous_at: datetime
    previous_run_id: uuid.UUID


class ControlTimelineResponse(ApiModel):
    tenant_id: uuid.UUID
    framework: str
    ref: str
    period_from: date
    period_to: date
    mapped_checks: int
    days: list[TimelineDay]
    coverage: TimelineCoverage
    changes: list[TimelineChange]


# ---------------------------------------------------------------- identity
# Everything here is redacted: users are UPN tokens, objects are id- tokens.


class SnapshotGap(ApiModel):
    section: str
    permission: str
    reason: str


class SnapshotCounts(ApiModel):
    members: int = 0
    guests: int = 0
    service_principals: int = 0
    groups: int = 0
    grants: int = 0
    privileged_grants: int = 0
    global_admins: int = 0
    unresolved: int = 0


class SnapshotSummary(ApiModel):
    id: uuid.UUID
    tenant_id: uuid.UUID
    taken_at: datetime
    completeness: Literal["complete", "partial"]
    missing: list[SnapshotGap]
    unknowns: dict[str, str]
    counts: SnapshotCounts


class SnapshotList(ApiModel):
    tenant: TenantRead | None
    snapshots: list[SnapshotSummary]


class CredentialInfo(ApiModel):
    type: Literal["secret", "certificate"]
    start_date_time: str | None = None
    end_date_time: str | None


class IdentityPrincipal(ApiModel):
    key: str
    kind: Literal["member", "guest", "service_principal", "group"]
    label: str
    enabled: bool | None
    created_at: datetime | None
    last_sign_in: datetime | None
    sign_in_unknown_reason: str | None
    home_domain: str | None
    owners: list[str] | None = None
    credentials: list[CredentialInfo] | None = None


class IdentityResource(ApiModel):
    key: str
    kind: Literal["directory_role", "group", "app_role", "oauth_scope"]
    name: str
    privileged: bool


AssignmentTypeName = Literal[
    "active", "eligible", "member", "owner", "app_permission", "delegated_grant"
]


class IdentityGrant(ApiModel):
    fingerprint: str
    assignment_type: AssignmentTypeName
    scope: str
    principal: IdentityPrincipal
    resource: IdentityResource
    attributes: dict[str, str | None]


class RoleHolder(ApiModel):
    assignment_type: AssignmentTypeName
    scope: str
    principal: IdentityPrincipal


class PrivilegedRole(ApiModel):
    role: IdentityResource
    holders: list[RoleHolder]


class AppPermission(ApiModel):
    name: str
    type: Literal["app_permission", "delegated_grant"]
    privileged: bool
    scope: str


class AppSummary(IdentityPrincipal):
    registered_here: bool
    owner_count: int
    permissions: list[AppPermission]
    credential_expiring_soon: datetime | None
    credential_expired: bool


class GuestDomain(ApiModel):
    domain: str
    guests: int
    disabled: int


class SnapshotDetail(SnapshotSummary):
    privileged_roles: list[PrivilegedRole]
    apps: list[AppSummary]
    guest_domains: list[GuestDomain]


class SnapshotGrants(ApiModel):
    snapshot: SnapshotSummary
    grants: list[IdentityGrant]


class SnapshotDiff(ApiModel):
    from_: SnapshotSummary = Field(alias="from")
    to: SnapshotSummary
    added: list[IdentityGrant]
    removed: list[IdentityGrant]


# ------------------------------------------------- access reviews (campaigns)

ItemGroupName = Literal["privileged_roles", "other_roles", "guests", "app_permissions", "groups"]
PrincipalKindName = Literal["member", "guest", "service_principal", "group"]
ReviewDecisionName = Literal["keep", "revoke", "needs_info"]
CampaignStatusName = Literal["open", "overdue", "completed"]
SuggestionName = Literal["revoke", "review", "keep"]


class BreakGlassChoice(ApiModel):
    key: str
    label: str
    enabled: bool | None
    assignment_type: AssignmentTypeName


class AccessSettingsRead(ApiModel):
    partner_domains: list[str]
    break_glass: list[str]
    global_admin_limit: int
    break_glass_choices: list[BreakGlassChoice]


class AccessSettingsUpdate(ApiModel):
    tenant_id: uuid.UUID | None = None
    partner_domains: list[str] = Field(default_factory=list, max_length=100)
    break_glass: list[str] = Field(default_factory=list, max_length=20)
    global_admin_limit: int = Field(default=4, ge=1, le=50)


class GroupChoice(ApiModel):
    key: str
    name: str
    members: int


class GroupChoices(ApiModel):
    groups: list[GroupChoice]


class CampaignScope(ApiModel):
    groups: list[ItemGroupName] = Field(min_length=1, max_length=5)
    group_keys: list[str] | None = Field(default=None, max_length=200)


class CampaignPreviewRequest(ApiModel):
    tenant_id: uuid.UUID | None = None
    scope: CampaignScope


class CampaignPreview(ApiModel):
    snapshot_id: uuid.UUID
    taken_at: datetime
    items: int
    by_group: dict[str, int]
    with_recommendations: int


class CampaignCreate(ApiModel):
    tenant_id: uuid.UUID | None = None
    name: str = Field(max_length=200)
    scope: CampaignScope
    reviewers: dict[ItemGroupName, str] = Field(default_factory=dict)
    due_at: datetime


class CampaignProgress(ApiModel):
    keep: int
    revoke: int
    needs_info: int
    undecided: int


class CampaignSummary(ApiModel):
    id: uuid.UUID
    name: str
    snapshot_id: uuid.UUID
    scope: CampaignScope
    reviewers: dict[str, str]
    due_at: datetime
    created_at: datetime
    created_by: str
    completed_at: datetime | None
    status: CampaignStatusName
    items: int
    progress: CampaignProgress
    privileged_items: int


class CampaignList(ApiModel):
    tenant: TenantRead | None
    campaigns: list[CampaignSummary]


class ItemPrincipal(ApiModel):
    key: str
    label: str
    kind: PrincipalKindName


class ItemResource(ApiModel):
    name: str
    privileged: bool


class RecommendationRow(ApiModel):
    code: str
    message: str
    suggestion: SuggestionName


class ReviewItemRow(ApiModel):
    id: uuid.UUID
    group: ItemGroupName
    reviewer: str
    fingerprint: str
    principal: ItemPrincipal
    resource: ItemResource
    assignment_type: AssignmentTypeName
    facts: dict[str, Any]
    recommendations: list[RecommendationRow]
    decision: ReviewDecisionName | None
    justification: str | None
    decided_by: str | None
    decided_at: datetime | None
    review_status: Literal["current", "stale", "removed"] | None


class EvidenceLink(ApiModel):
    framework: str
    framework_name: str
    control_ref: str


class CampaignDetail(CampaignSummary):
    snapshot_taken_at: datetime | None
    group_labels: dict[str, str]
    item_list: list[ReviewItemRow]
    evidence: list[EvidenceLink]


class DecisionRequest(ApiModel):
    item_ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)
    decision: ReviewDecisionName
    justification: str | None = Field(default=None, max_length=4000)


class SheetRequest(ApiModel):
    reviewer: str | None = Field(default=None, max_length=200)
    format: Literal["xlsx", "csv"] = "xlsx"


class CampaignWriteResponse(ApiModel):
    message: str
    campaign: CampaignDetail


RemediationStateName = Literal[
    "planned", "executed", "verified", "not_observed", "failed", "blocked"
]


class RemediationRow(ApiModel):
    """What became of one revoke decision. Labels and tokens only, never raw IDs."""

    id: uuid.UUID
    item_id: uuid.UUID
    principal: ItemPrincipal
    resource: ItemResource
    assignment_type: AssignmentTypeName
    state: RemediationStateName
    state_label: str
    action: str | None
    blocked_reason: str | None
    error: str | None
    mode: Literal["script", "direct"] | None
    executed_at: datetime | None
    checked_at: datetime | None


class RemediationCounts(ApiModel):
    planned: int
    executed: int
    verified: int
    not_observed: int
    failed: int
    blocked: int


class RemediationView(ApiModel):
    campaign_id: uuid.UUID
    items: list[RemediationRow]
    counts: RemediationCounts
    open: int
    direct_execution_enabled: bool


class ScriptRequest(ApiModel):
    # The script holds real object IDs so it can run: an explicit opt-in.
    include_raw_ids: bool = False


class CoverageCounts(ApiModel):
    unreviewed: int
    current: int
    stale: int
    privileged_unreviewed: int
    not_covered: int
    privileged_not_covered: int


class CoverageGrant(ApiModel):
    fingerprint: str
    status: Literal["unreviewed", "current", "stale"]
    reason: str
    principal: ItemPrincipal
    resource: ItemResource
    assignment_type: AssignmentTypeName


class SnapshotRef(ApiModel):
    id: uuid.UUID
    taken_at: datetime


class LastReview(ApiModel):
    id: uuid.UUID
    name: str
    completed_at: datetime


class AccessCoverage(ApiModel):
    snapshot: SnapshotRef | None
    last_review: LastReview | None
    counts: CoverageCounts | None
    open_campaigns: int
    overdue_campaigns: int
    summary: str
    grants: list[CoverageGrant]


class AccessOverview(ApiModel):
    """Excommunicado (access reviews) on the overview: only for the present."""

    summary: str
    snapshot_taken_at: datetime | None
    last_review: LastReview | None
    privileged_unreviewed: int
    stale: int
    open_campaigns: int
    overdue_campaigns: int


OverviewResponse.model_rebuild()


# ------------------------------------------------------------------ sign-in (Phase 12)


class LoginRequest(ApiModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=1024)


class AuthSession(ApiModel):
    login_required: bool
    owner_configured: bool
    signed_in: bool
    username: str | None = None
    csrf_token: str | None = None


# ------------------------------------------------------------------ collection


class IngestTokenCreate(ApiModel):
    name: str = Field(min_length=1, max_length=80)


class IngestTokenRead(ApiModel):
    id: uuid.UUID
    name: str
    scope: str
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None


class IngestTokenCreated(ApiModel):
    token: str  # shown once; only an Argon2 hash is stored
    ingest_token: IngestTokenRead


class IngestTokenList(ApiModel):
    tenant: TenantRead
    tokens: list[IngestTokenRead]


class IngestResponse(ApiModel):
    # Deliberately minimal: an ingest token can't read anything back.
    created: bool
    run_id: uuid.UUID
    message: str


# ------------------------------------------------------------------ alerts

AlertKindName = Literal[
    "privileged_grant",
    "drift",
    "stale_ruling",
    "overdue_campaign",
    "expiring_credential",
    "document_review",
]


class AlertChannelCreate(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["generic", "teams"]
    url: str = Field(min_length=1, max_length=2000)
    kinds: list[AlertKindName] = Field(min_length=1)


class AlertChannelUpdate(ApiModel):
    kinds: list[AlertKindName] | None = None
    enabled: bool | None = None


class AlertDeliveryRead(ApiModel):
    attempted_at: datetime
    status: str
    alert_count: int
    http_status: int | None
    error: str | None


class AlertChannelRead(ApiModel):
    id: uuid.UUID
    name: str
    kind: Literal["generic", "teams"]
    url_hint: str
    kinds: list[AlertKindName]
    enabled: bool
    created_at: datetime
    last_delivery: AlertDeliveryRead | None


class AlertRead(ApiModel):
    key: str
    kind: AlertKindName
    kind_label: str
    title: str
    detail: str
    link: str
    occurred_at: datetime | None
    pending_for: list[uuid.UUID]


class AlertKindOption(ApiModel):
    kind: AlertKindName
    label: str


class AlertsView(ApiModel):
    tenant: TenantRead
    kinds: list[AlertKindOption]
    channels: list[AlertChannelRead]
    alerts: list[AlertRead]


class AlertDeliveryResult(ApiModel):
    channel_id: uuid.UUID
    channel_name: str
    status: Literal["sent", "failed", "test", "nothing_new"]
    alert_count: int
    http_status: int | None
    error: str | None


class ConfigDriftRead(ApiModel):
    id: uuid.UUID
    drift_uid: str
    monitor_uid: str
    monitor_name: str | None = None
    resource_type: str
    resource_name_redacted: str
    instance_redacted: dict[str, Any]
    properties_redacted: list[Any]
    first_reported_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    status: Literal["active", "fixed", "gone"]
    resolved_at: datetime | None
    last_run_id: uuid.UUID


class TcmMonitorRead(ApiModel):
    monitor_uid: str
    display_name: str
    status: str
    baseline_fingerprint: str | None
    baseline_changed_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime


class ConfigDriftList(ApiModel):
    tenant: TenantRead | None
    monitors: list[TcmMonitorRead]
    drifts: list[ConfigDriftRead]
    counts: dict[str, int]


class PortfolioSource(ApiModel):
    tool: Tool
    last_run_at: datetime | None
    quiet: bool


class PortfolioRow(ApiModel):
    tenant: TenantRead
    frameworks: dict[str, dict[str, int]]
    sources: list[PortfolioSource]
    active_drift: int | None
    privileged_unreviewed: int | None
    access_summary: str | None
    last_writ_at: datetime | None
    attention: list[str]


class PortfolioFramework(ApiModel):
    key: str
    name: str


class Portfolio(ApiModel):
    at: datetime
    quiet_days: int
    frameworks: list[PortfolioFramework]
    tenants: list[PortfolioRow]


class TenantDisagreementRow(ApiModel):
    tenant: TenantRead
    group: str
    title: str
    note: str | None
    failing: list[WitnessCheck]
    passing: list[WitnessCheck]


class DisagreementReport(ApiModel):
    at: datetime
    freshness_days: int
    groups: int
    rows: list[TenantDisagreementRow]


class CheckpointRead(ApiModel):
    seq: int
    tree_size: int
    root_hash: str
    created_at: datetime
    created: bool = False


class TimestampRead(ApiModel):
    seq: int
    checkpoint_seq: int
    tsa: str
    gen_time: str
    verified: bool
    message: str


class CheckpointList(ApiModel):
    algorithm: str
    checkpoints: list[CheckpointRead]
    timestamps: list[TimestampRead] = Field(default_factory=list)
    timestamps_enabled: bool = False


class InclusionProof(ApiModel):
    seq: int
    entry_hash: str
    leaf_index: int
    checkpoint_seq: int
    tree_size: int
    root_hash: str
    algorithm: str
    path: list[str]


class CheckpointRef(ApiModel):
    seq: int
    tree_size: int
    root_hash: str


class ConsistencyProof(ApiModel):
    first: CheckpointRef
    second: CheckpointRef
    algorithm: str
    path: list[str]


# ------------------------------------------------------------------ evidence requests (v3 M6)

RequestStatusName = Literal["provided", "partial", "missing"]


class RequestCounts(ApiModel):
    provided: int
    partial: int
    missing: int


class RequestListRow(ApiModel):
    id: str
    title: str
    auditor: str | None
    framework: str | None
    source_file: str
    created_at: datetime
    requests: int
    counts: RequestCounts


class RequestListIndex(ApiModel):
    tenant: TenantRead | None
    lists: list[RequestListRow]


class RequestLinkRead(ApiModel):
    id: str
    kind: Literal["control", "document"]
    origin: Literal["suggested", "owner"]
    status: MappingStatus
    reason: str
    label: str
    detail: str
    has_evidence: bool
    framework: str | None = None
    control_ref: str | None = None
    control_status: str | None = None
    stale: bool = False
    evidence_id: str | None = None
    artifact_sha256: str | None = None


class EvidenceRequestRead(ApiModel):
    id: str
    position: int
    ref: str
    text: str
    hint: str | None
    due: date | None
    status: RequestStatusName
    reason: str
    links: list[RequestLinkRead]


class RequestListDetail(ApiModel):
    id: str
    title: str
    auditor: str | None
    framework: str | None
    source_file: str
    source_sha256: str
    created_at: datetime
    at: datetime
    counts: RequestCounts
    requests: list[EvidenceRequestRead]


class RequestLinkDecision(ApiModel):
    decision: Literal["approve", "reject"]


class RequestLinkCreate(ApiModel):
    framework: str | None = Field(default=None, max_length=60)
    control_ref: str | None = Field(default=None, max_length=80)
    evidence_id: uuid.UUID | None = None


# ------------------------------------------------------------------ workload identities (v4 M1)

WorkloadLevel = Literal["critical", "high", "medium", "low", "none"]


class WorkloadFinding(ApiModel):
    code: str
    level: WorkloadLevel
    message: str


class WorkloadRead(ApiModel):
    key: str
    label: str
    level: WorkloadLevel
    tier: Literal["tier0", "high", "standard", "none"]
    permissions: list[str]
    findings: list[WorkloadFinding]
    usage: str


class WorkloadCounts(ApiModel):
    critical: int
    high: int
    medium: int
    low: int
    none: int


class WorkloadList(ApiModel):
    snapshot_id: str
    taken_at: datetime
    counts: WorkloadCounts
    workloads: list[WorkloadRead]


# ------------------------------------------------------------------ paths to tier 0 (v4 M2)


class Tier0Step(ApiModel):
    from_: str = Field(alias="from")
    relation: str
    to: str


class Tier0Path(ApiModel):
    key: str
    label: str
    kind: str
    direct: bool
    reason: str
    steps: list[Tier0Step]
    sentence: str


class Tier0Report(ApiModel):
    snapshot_id: str
    taken_at: datetime
    holders: int
    direct: int
    paths: list[Tier0Path]


# ------------------------------------------------------------- separation of duties (v4 M3)


class SodRuleSide(ApiModel):
    name: str
    items: list[str]


class SodRuleRead(ApiModel):
    id: str
    title: str
    why: str
    sides: list[SodRuleSide]
    sources: list[dict[str, str]]
    frameworks: dict[str, list[str]]
    origin: str


class SodHeldSide(ApiModel):
    name: str
    via: list[str]


class SodMatchRead(ApiModel):
    rule_id: str
    rule_title: str
    key: str
    label: str
    kind: str
    sides: list[SodHeldSide]
    sentence: str


class SodReport(ApiModel):
    snapshot_id: str
    taken_at: datetime
    rules: list[SodRuleRead]
    matches: list[SodMatchRead]


# ------------------------------------------------------------ review quality (v4 M5)


class DelegateRequest(ApiModel):
    item_ids: list[uuid.UUID] = Field(min_length=1, max_length=5000)
    to_reviewer: str = Field(min_length=1, max_length=200)


class ReminderResponse(ApiModel):
    message: str
    reviewers: dict[str, int]


class QualityFlag(ApiModel):
    code: str
    text: str


class ReviewerQualityRead(ApiModel):
    actor: str
    decisions: int
    items: int
    kept: int
    revoked: int
    needs_info: int
    in_bulk: int
    by_sheet: int
    median_ms_between_decisions: int | None
    flags: list[QualityFlag]
    rubber_stamp: bool


class StreakRead(ApiModel):
    reviews: int
    text: str


class CampaignQualityRead(ApiModel):
    rules: dict[str, int]
    reviewers: list[ReviewerQualityRead]
    rubber_stamps: list[str]
    streaks: dict[str, StreakRead]


# ------------------------------------------------------------ Conditional Access (v5 M1)


class CaSnapshotRead(ApiModel):
    id: str
    taken_at: datetime
    policy_count: int
    missing: list[str]


class CaPolicyRead(ApiModel):
    id: str
    name: str
    state: str
    state_label: str
    text: str
    modified: str | None = None


class CaChange(ApiModel):
    at: datetime
    snapshot_id: str
    kind: Literal["added", "removed", "changed"]
    policy: str
    lines: list[str]


class CaOverview(ApiModel):
    tenant: TenantRead | None
    snapshots: list[CaSnapshotRead]
    current: CaSnapshotRead | None
    policies: list[CaPolicyRead]
    changes: list[CaChange]


# ------------------------------------------- authentication methods and Secure Score (v5 M2)


class AuthMethodRead(ApiModel):
    name: str
    enabled: bool
    weak: bool
    text: str


class AuthMethodsChange(ApiModel):
    at: datetime
    lines: list[str]


class SecureScoreDayRead(ApiModel):
    day: str
    current: str  # Microsoft's number, as reported; never a status or percentage
    max: str


class PostureOverview(ApiModel):
    tenant: TenantRead | None
    methods_taken_at: datetime | None
    migration: str | None
    methods: list[AuthMethodRead]
    method_changes: list[AuthMethodsChange]
    score: str | None
    days: list[SecureScoreDayRead]
    score_changes: list[str]


# ------------------------------------------------------- policy repository (v5 M3)


class PolicyCommitRead(ApiModel):
    sha: str
    author: str
    committed_at: str
    subject: str


class PolicySyncRead(ApiModel):
    id: str
    synced_at: datetime
    commit: str
    author: str
    committed_at: str
    changes: list[str]
    commits: list[PolicyCommitRead]


class PolicyOverview(ApiModel):
    tenant: TenantRead | None
    managed: bool
    syncs: list[PolicySyncRead]
    drift: list[str]


# --------------------------------------------------------- policy documents (v5 M4)


class DocumentControlRef(ApiModel):
    framework: str
    ref: str


class DocumentControlRead(DocumentControlRef):
    title: str


class DocumentReviewRead(ApiModel):
    reviewed_at: datetime
    reviewer: str
    version: str
    note: str


class DocumentRead(ApiModel):
    id: str
    title: str
    owner: str
    location: str
    review_every_days: int
    cadence: str
    version: str | None
    state: str | None  # current, due_soon, overdue
    state_label: str | None
    reason: str | None
    last_reviewed: datetime | None
    next_review: datetime | None
    controls: list[DocumentControlRead]
    reviews: list[DocumentReviewRead]


class DocumentsOverview(ApiModel):
    tenant: TenantRead | None
    at: datetime
    documents: list[DocumentRead]


class DocumentCreate(ApiModel):
    tenant_id: uuid.UUID | None = None
    title: str
    owner: str
    location: str = ""
    review_every: str  # days, or "monthly", "quarterly", "twice a year", "annually"...
    version: str
    last_reviewed_at: datetime
    controls: list[DocumentControlRef]


class DocumentReviewCreate(ApiModel):
    tenant_id: uuid.UUID | None = None
    reviewer: str
    version: str
    note: str = ""
    reviewed_at: datetime | None = None


class DocumentWriteResponse(ApiModel):
    message: str
    document: DocumentRead
