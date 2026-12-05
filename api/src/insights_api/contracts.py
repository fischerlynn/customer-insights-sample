"""Shared types between the pure analysis code and the web/database layer.

Everything here is plain data or a Protocol. Nothing in this module imports
FastAPI, SQLAlchemy or any network client, so the analysis packages
(``ingest``, ``analytics``, ``narrative``, ``decisions``, ``synth``) can be
tested without a database or a running server.

Every result the product shows carries a :class:`Tier`, which records how the
value was produced. The rule of the codebase is that a higher tier is used
only where a lower one cannot do the job.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol, runtime_checkable

Number = int | float


class Tier(StrEnum):
    """How a value was produced, from least to most model involvement."""

    COMPUTED = "computed"  # arithmetic, set membership, SQL; no model at all
    LEARNED = "learned"  # a fitted statistical model, validated on held-out history
    DECISION = "decision"  # a typed judgement (yes/no, score) from a decision model
    GENERATED = "generated"  # free text from a language model


@dataclass(frozen=True, slots=True)
class Provenance:
    tier: Tier
    method: str  # short machine-readable name, e.g. "lift_ratio", "logistic_regression"
    detail: str | None = None  # one sentence a person can read


# --------------------------------------------------------------------------- #
# Ingestion: the privacy gate
# --------------------------------------------------------------------------- #

REQUIRED_COLUMNS: tuple[str, ...] = (
    "customer_ref",
    "occurred_at",
    "amount",
    "category",
    "channel",
)


@dataclass(frozen=True, slots=True)
class TransactionRow:
    """One pseudonymized purchase. ``customer_ref`` is an opaque reference."""

    customer_ref: str
    occurred_at: datetime  # timezone-aware, UTC
    amount_cents: int
    category: str
    channel: str


class GateSeverity(StrEnum):
    ERROR = "error"  # the file is rejected
    WARNING = "warning"  # accepted, but worth a person's attention


@dataclass(frozen=True, slots=True)
class GateCheck:
    code: str  # stable identifier, e.g. "identifier_column", "email_values"
    severity: GateSeverity
    column: str | None
    message: str
    sample_count: int = 0  # how many rows tripped the check; never the values themselves


@dataclass(frozen=True, slots=True)
class GateReport:
    accepted: bool
    checks: tuple[GateCheck, ...]
    columns: tuple[str, ...]
    row_count: int


@dataclass(frozen=True, slots=True)
class IngestResult:
    report: GateReport
    rows: tuple[TransactionRow, ...]  # empty when the file is rejected


# --------------------------------------------------------------------------- #
# Analytics: the profile
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class ProfileParams:
    valuable_quantile: float = 0.90  # top 10% by spend are "most valuable"
    holdout_days: int = 180  # length of the held-out outcome window
    min_cell: int = 10  # groups smaller than this are suppressed
    holdout_lift_threshold: float = 1.5  # the profile must reach this lift on holdout
    profile_min_traits: int = 2  # traits a customer must match to "fit the profile"
    promising_tenure_days: int = 120  # "recent" customers eligible to be "promising"
    promising_top_fraction: float = 0.10  # share of recent customers flagged promising
    model_margin: float = 0.10  # relative gain the learned model needs over the rule
    seed: int = 7


class EvidenceKind(StrEnum):
    COHORT = "cohort"
    TRAIT = "trait"
    HOLDOUT = "holdout"
    MODEL_COMPARISON = "model_comparison"


@dataclass(frozen=True, slots=True)
class EvidenceDraft:
    """A checkable fact produced by the analysis, before it has a database id.

    ``key`` is unique within one :class:`ProfileResult` (for example
    ``"trait:multi_category"``). The web layer assigns a UUID when it stores
    the record and keeps the mapping key -> id.
    """

    key: str
    kind: EvidenceKind
    label: str  # human-readable, e.g. "Bought in three or more categories"
    values: Mapping[str, Number | str]  # the numbers behind the statement
    n: int | None  # size of the group the statement rests on
    suppressed: bool  # True when n < min_cell: values must not be shown or cited


@dataclass(frozen=True, slots=True)
class TraitResult:
    evidence_key: str
    key: str  # e.g. "multi_category"
    label: str
    share_valuable: float  # share of most-valuable customers with the trait
    share_all: float  # share of all customers with the trait
    lift: float  # share_valuable / share_all
    n_valuable: int  # most-valuable customers with the trait
    n_all: int  # all customers with the trait
    suppressed: bool


@dataclass(frozen=True, slots=True)
class HoldoutResult:
    evidence_key: str
    passed: bool
    value: float  # observed lift on the held-out window
    threshold: float
    matched_customers: int  # customers who fit the profile before the cutoff
    outcome_rate_matched: float  # share of those who were high-value afterwards
    outcome_rate_all: float  # the same share across everyone


class PromisingMethod(StrEnum):
    LEARNED = "learned"  # the fitted model beat the rule by the required margin
    COMPUTED = "computed"  # it did not, so the simple rule is used


@dataclass(frozen=True, slots=True)
class ModelComparison:
    evidence_key: str
    method: PromisingMethod
    reason: str  # one sentence, e.g. "Model precision 0.41 vs rule 0.33 (+24%)"
    k: int  # how many customers each scorer was allowed to pick
    baseline_name: str
    baseline_precision_at_k: float
    challenger_name: str
    challenger_precision_at_k: float
    challenger_brier: float | None
    margin_required: float
    evaluated_customers: int


@dataclass(frozen=True, slots=True)
class CustomerScore:
    customer_ref: str
    segments: tuple[str, ...]  # any of "valuable", "promising"
    orders: int
    total_spend_cents: int
    first_purchase_at: datetime
    last_purchase_at: datetime
    promising_score: float | None  # 0..1; None when the customer is not "recent"
    matched_trait_keys: tuple[str, ...]  # TraitResult.key values this customer matches
    features: Mapping[str, Number]


@dataclass(frozen=True, slots=True)
class ProfileResult:
    observation_start: datetime
    cutoff: datetime  # history before this is used to build the profile
    holdout_end: datetime  # history between cutoff and here is used only to test it
    total_customers: int
    valuable_customers: int
    cohort_definition: str  # one sentence
    cohort_evidence_key: str
    traits: tuple[TraitResult, ...]  # ordered by lift, highest first
    holdout: HoldoutResult
    promising: ModelComparison
    evidence: tuple[EvidenceDraft, ...]
    customers: tuple[CustomerScore, ...]  # scored as of the end of the data


# --------------------------------------------------------------------------- #
# Narrative: the written summary and its validation
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    """Stored evidence as the narrative layer sees it. ``id`` is the database UUID."""

    id: str
    kind: EvidenceKind
    label: str
    values: Mapping[str, Number | str]
    n: int | None
    suppressed: bool


@dataclass(frozen=True, slots=True)
class Claim:
    text: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NarrativeDraft:
    claims: tuple[Claim, ...]


@dataclass(frozen=True, slots=True)
class NarrativeContext:
    """What a narrative provider is allowed to see: evidence only, never raw rows."""

    evidence: Sequence[EvidenceRecord]  # non-suppressed records only
    facts: Mapping[str, Number | str] = field(default_factory=dict)


@runtime_checkable
class NarrativeProvider(Protocol):
    """Writes the summary. Implementations: offline stub, a real language model."""

    name: str

    async def generate(self, context: NarrativeContext) -> NarrativeDraft: ...


@dataclass(frozen=True, slots=True)
class Judgement:
    supported: bool
    score: float  # 0..1
    confidence: float | None
    provider: str
    model: str | None = None
    detail: str | None = None


@runtime_checkable
class DecisionModel(Protocol):
    """Answers one narrow question: is this sentence supported by this evidence?"""

    name: str
    tier: Tier

    async def is_supported(self, claim: str, evidence: Sequence[EvidenceRecord]) -> Judgement: ...


class NarrativeSource(StrEnum):
    LLM = "llm"  # the provider's text passed every check
    TEMPLATE = "template"  # a check failed (or there was nothing to cite); fixed wording used


class ValidationStatus(StrEnum):
    PASSED = "passed"
    REJECTED = "rejected"  # the provider's text was discarded
    SKIPPED = "skipped"  # no provider call was made


@dataclass(frozen=True, slots=True)
class ValidationCheck:
    name: str  # "citations_exist" | "numbers_match" | "claims_supported" | "shape"
    passed: bool
    tier: Tier  # how the check itself was performed
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class SentenceCheck:
    """One check's outcome for one sentence. ``passed`` is None when the check did not run."""

    name: str
    passed: bool | None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class SentenceReport:
    """What the validator found for one sentence of the provider's draft. Reporting only."""

    text: str
    evidence_ids: tuple[str, ...]
    checks: tuple[SentenceCheck, ...]
    decision_score: float | None  # only when a decision model (not arithmetic) scored it


@dataclass(frozen=True, slots=True)
class ValidatedNarrative:
    source: NarrativeSource
    provider: str  # which provider was asked (even when its text was rejected)
    claims: tuple[Claim, ...]  # safe to show: every id is in the allowed set
    status: ValidationStatus
    checks: tuple[ValidationCheck, ...]
    reasons: tuple[str, ...]  # why the provider's text was rejected, if it was
    # The provider's draft, sentence by sentence, with each check's outcome.
    sentences: tuple[SentenceReport, ...] = ()
