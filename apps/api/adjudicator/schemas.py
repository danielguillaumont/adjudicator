"""API schemas (Pydantic v2). JSON uses camelCase; Python uses snake_case.

Secrets never appear here: tenants expose no redaction salt, runs expose no
storage paths, and check results expose only redacted details.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

Tool = Literal["scubagear", "maester", "manual"]
Outcome = Literal["pass", "fail", "warn", "manual", "skipped", "error", "not_applicable"]
MappingOrigin = Literal["curated", "ai_suggested", "owner"]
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


class FrameworkRead(ApiModel):
    id: uuid.UUID
    key: str
    name: str
    version: str
    licence: str
    text_included: bool


class ControlRead(ApiModel):
    id: uuid.UUID
    framework_id: uuid.UUID
    ref: str
    title: str
    text: str | None
    family: str | None
    freshness_days: int


class MappingRead(ApiModel):
    id: uuid.UUID
    check_ref: str
    control_id: uuid.UUID
    origin: MappingOrigin
    status: MappingStatus
    rationale: str
    citation_excerpt: str | None
    created_at: datetime
    decided_at: datetime | None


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
