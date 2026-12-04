"""HTTP response and request bodies. Field names are the public contract: do not rename."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from insights_api.contracts import Tier

JsonNumber = int | float
SegmentName = Literal["valuable", "promising"]
MethodName = Literal["learned", "computed"]


class Schema(BaseModel):
    model_config = ConfigDict(frozen=True)


class ProvenanceOut(Schema):
    tier: Tier
    method: str
    detail: str | None = None


# --- identity ---------------------------------------------------------------


class TenantOut(Schema):
    id: UUID
    name: str
    slug: str


class MeOut(Schema):
    sub: str
    name: str | None
    email: str | None
    roles: list[str]
    tenant: TenantOut


# --- datasets ---------------------------------------------------------------


class GateCheckOut(Schema):
    code: str
    severity: Literal["error", "warning"]
    column: str | None
    message: str
    sample_count: int


class GateReportOut(Schema):
    accepted: bool
    row_count: int
    columns: list[str]
    checks: list[GateCheckOut]
    provenance: ProvenanceOut


class DatasetOut(Schema):
    id: UUID
    name: str
    status: Literal["accepted", "rejected"]
    row_count: int
    customer_count: int
    period_start: datetime | None
    period_end: datetime | None
    sha256: str
    uploaded_by: str
    created_at: datetime
    gate_report: GateReportOut


class DatasetList(Schema):
    items: list[DatasetOut]


# --- profiles ---------------------------------------------------------------


class EvidenceOut(Schema):
    id: UUID
    kind: Literal["cohort", "trait", "holdout", "model_comparison"]
    label: str
    values: dict[str, JsonNumber | str]
    n: int | None
    suppressed: bool


class TraitOut(Schema):
    evidence_id: UUID
    key: str
    label: str
    share_valuable: float | None
    share_all: float | None
    lift: float | None
    n_valuable: int | None
    n_all: int | None
    suppressed: bool
    provenance: ProvenanceOut


class ClaimOut(Schema):
    text: str
    evidence_ids: list[UUID]


class ValidationCheckOut(Schema):
    name: str
    passed: bool
    tier: str
    detail: str | None


class NarrativeValidationOut(Schema):
    status: Literal["passed", "rejected", "skipped"]
    checks: list[ValidationCheckOut]
    reasons: list[str]


class NarrativeOut(Schema):
    source: Literal["llm", "template"]
    provider: str
    claims: list[ClaimOut]
    validation: NarrativeValidationOut
    provenance: ProvenanceOut


class WindowsOut(Schema):
    observation_start: datetime
    cutoff: datetime
    holdout_end: datetime


class CohortOut(Schema):
    total_customers: int
    valuable_customers: int
    definition: str
    evidence_id: UUID
    provenance: ProvenanceOut


class HoldoutOut(Schema):
    passed: bool
    metric: Literal["lift"]
    value: float
    threshold: float
    matched_customers: int
    outcome_rate_matched: float
    outcome_rate_all: float
    evidence_id: UUID
    provenance: ProvenanceOut


class BaselineOut(Schema):
    name: str
    precision_at_k: float


class ChallengerOut(Schema):
    name: str
    precision_at_k: float
    brier: float | None


class PromisingOut(Schema):
    method: MethodName
    reason: str
    k: int
    evaluated_customers: int
    margin_required: float
    baseline: BaselineOut
    challenger: ChallengerOut
    evidence_id: UUID
    provenance: ProvenanceOut


class ProfileSummaryOut(Schema):
    id: UUID
    dataset_id: UUID
    dataset_name: str
    status: Literal["validated", "failed_validation", "published"]
    created_at: datetime
    created_by: str
    published_at: datetime | None
    published_by: str | None
    holdout_passed: bool
    promising_method: MethodName


class ProfileDetailOut(ProfileSummaryOut):
    windows: WindowsOut
    cohort: CohortOut
    traits: list[TraitOut]
    holdout: HoldoutOut
    promising: PromisingOut
    narrative: NarrativeOut
    evidence: list[EvidenceOut]


class ProfileList(Schema):
    items: list[ProfileSummaryOut]


class CreateProfileIn(Schema):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dataset_id: UUID


# --- customers --------------------------------------------------------------


class CustomerSummaryOut(Schema):
    customer_ref: str
    segments: list[SegmentName]
    orders: int
    total_spend_cents: int
    last_purchase_at: datetime
    promising_score: float | None
    matched_traits: int


class CustomerList(Schema):
    items: list[CustomerSummaryOut]
    total: int
    limit: int
    offset: int
    profile_id: UUID


class InsightOut(Schema):
    score: int = Field(ge=0, le=100)
    band: Literal["low", "medium", "high"]
    claims: list[ClaimOut]
    cited_evidence: list[EvidenceOut]
    provenance: ProvenanceOut


class CustomerPromisingOut(Schema):
    score: float | None
    method: MethodName
    provenance: ProvenanceOut


class CustomerTransactionOut(Schema):
    id: UUID
    occurred_at: datetime
    amount_cents: int
    category: str
    channel: str


class CustomerDetailOut(CustomerSummaryOut):
    profile_id: UUID
    first_purchase_at: datetime
    features: dict[str, JsonNumber]
    insight: InsightOut
    promising: CustomerPromisingOut
    transactions: list[CustomerTransactionOut]


# --- admin ------------------------------------------------------------------


class AuditEntryOut(Schema):
    seq: int
    at: datetime
    actor: str
    action: str
    resource: str
    detail: dict[str, Any]
    prev_hash: str
    hash: str


class AuditList(Schema):
    items: list[AuditEntryOut]
    total: int


class AuditVerification(Schema):
    valid: bool
    entries: int
    first_invalid_seq: int | None


# --- health -----------------------------------------------------------------


class HealthOut(Schema):
    status: Literal["ok"]


class ReadinessOut(Schema):
    status: Literal["ok", "unavailable"]
    checks: dict[str, Literal["ok", "error"]]
