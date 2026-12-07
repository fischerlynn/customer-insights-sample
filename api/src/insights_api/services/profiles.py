"""Building, reading and publishing profiles.

The pipeline is split into three phases so no database connection is held
while slow work happens:

1. read the dataset's rows under one tenant transaction;
2. with no connection open, build the profile in a worker thread and ask the
   narrative provider (and decision model) for a validated summary;
3. write the profile, its evidence, scored customers and an audit entry
   under a second tenant transaction.

Every build is recorded (``services.builds``): the build row is committed
before phase 1, and each stage is appended in its own short transaction as
soon as its result exists, so the build can be followed live.

The evidence ids are assigned before phase 2, so the narrative is validated
against exactly the records that phase 3 stores for this tenant and profile.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from functools import partial
from typing import Any
from uuid import UUID

import anyio
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.analytics import build_profile
from insights_api.auth import Principal
from insights_api.contracts import (
    DecisionModel,
    EvidenceRecord,
    NarrativeContext,
    NarrativeProvider,
    NarrativeSource,
    ProfileParams,
    ProfileResult,
    PromisingMethod,
    Provenance,
    Tier,
    TraitResult,
    TransactionRow,
    ValidatedNarrative,
)
from insights_api.db import Database
from insights_api.errors import ConflictError, NotFoundError
from insights_api.models import Dataset, Evidence, Profile, ProfileCustomer, Transaction
from insights_api.narrative import write_validated_narrative
from insights_api.schemas import NarrativeOut, ProfileDetailOut, ProfileSummaryOut
from insights_api.services import audit, decision_budget
from insights_api.services.builds import (
    BuildRecorder,
    CountingDecisionModel,
    gate_counts,
    narrative_stage,
    short_error,
    start_build,
)
from insights_api.services.datasets import get_dataset_row
from insights_api.services.evidence import (
    evidence_list,
    evidence_record,
    evidence_row,
    provenance_out,
)

TRAIT_PROVENANCE = Provenance(
    Tier.COMPUTED, "lift_ratio", "Share among the most valuable customers over share among all."
)
COHORT_PROVENANCE = Provenance(
    Tier.COMPUTED, "spend_quantile", "Customers at or above the spend quantile before the cutoff."
)
HOLDOUT_PROVENANCE = Provenance(
    Tier.COMPUTED,
    "holdout_lift",
    "Outcome rate of customers who fit the profile, over the rate for everyone, after the cutoff.",
)


def promising_provenance(method: str, promising: Mapping[str, Any]) -> Provenance:
    if method == PromisingMethod.LEARNED:
        return Provenance(
            Tier.LEARNED,
            str(promising["challenger_name"]),
            "Fitted model; used because it beat the rule on held-out history by the margin.",
        )
    return Provenance(
        Tier.COMPUTED,
        str(promising["baseline_name"]),
        "Recency, frequency and spend rule; the fitted model did not beat it by the margin.",
    )


def _narrative_provenance(narrative: ValidatedNarrative) -> Provenance:
    if narrative.source == NarrativeSource.LLM:
        return Provenance(
            Tier.GENERATED, narrative.provider, "Language model text that passed every check."
        )
    return Provenance(Tier.COMPUTED, "template", "Fixed wording filled from the evidence.")


# --- phase 1: read ----------------------------------------------------------


async def _load_rows(
    database: Database, tenant_id: UUID, dataset_id: UUID
) -> tuple[Dataset, list[TransactionRow]]:
    async with database.tenant_session(tenant_id) as session:
        dataset = await get_dataset_row(session, tenant_id, dataset_id)
        if dataset.status != "accepted":
            raise ConflictError("A profile can only be built from an accepted dataset.")
        result = await session.execute(
            select(
                Transaction.customer_ref,
                Transaction.occurred_at,
                Transaction.amount_cents,
                Transaction.category,
                Transaction.channel,
            ).where(Transaction.tenant_id == tenant_id, Transaction.dataset_id == dataset_id)
        )
        rows = [TransactionRow(*row) for row in result]
    return dataset, rows


# --- phase 2: compute and narrate (no connection held) ------------------------


async def _narrate(
    result: ProfileResult,
    records: Sequence[EvidenceRecord],
    *,
    provider: NarrativeProvider,
    decision_model: DecisionModel,
) -> ValidatedNarrative:
    context = NarrativeContext(
        evidence=[r for r in records if not r.suppressed],
        facts={
            "total_customers": result.total_customers,
            "valuable_customers": result.valuable_customers,
            "holdout_lift": result.holdout.value,
            "holdout_threshold": result.holdout.threshold,
            "promising_method": result.promising.method.value,
        },
    )
    return await write_validated_narrative(
        context,
        provider=provider,
        decision_model=decision_model,
        allowed={r.id: r for r in records},
    )


def _narrative_json(narrative: ValidatedNarrative) -> dict[str, Any]:
    out = NarrativeOut.model_validate(
        {
            "source": narrative.source.value,
            "provider": narrative.provider,
            "claims": [
                {"text": c.text, "evidence_ids": list(c.evidence_ids)} for c in narrative.claims
            ],
            "validation": {
                "status": narrative.status.value,
                "checks": [
                    {"name": c.name, "passed": c.passed, "tier": c.tier.value, "detail": c.detail}
                    for c in narrative.checks
                ],
                "reasons": list(narrative.reasons),
            },
            "provenance": provenance_out(_narrative_provenance(narrative)),
        }
    )
    return out.model_dump(mode="json")


# --- phase 3: write ---------------------------------------------------------


def _trait_json(trait: TraitResult, evidence_id: UUID) -> dict[str, Any]:
    return {"evidence_id": str(evidence_id), **dataclasses.asdict(trait)}


def _profile_row(
    *,
    tenant_id: UUID,
    profile_id: UUID,
    dataset_id: UUID,
    created_by: str,
    result: ProfileResult,
    ids: Mapping[str, UUID],
    narrative: ValidatedNarrative,
    params: ProfileParams,
    build_id: UUID | None = None,
) -> Profile:
    promising = dataclasses.asdict(result.promising)
    promising["method"] = result.promising.method.value
    return Profile(
        tenant_id=tenant_id,
        id=profile_id,
        dataset_id=dataset_id,
        status="validated" if result.holdout.passed else "failed_validation",
        created_at=datetime.now(UTC),
        created_by=created_by,
        holdout_passed=result.holdout.passed,
        promising_method=result.promising.method.value,
        observation_start=result.observation_start,
        cutoff=result.cutoff,
        holdout_end=result.holdout_end,
        total_customers=result.total_customers,
        valuable_customers=result.valuable_customers,
        cohort_definition=result.cohort_definition,
        cohort_evidence_id=ids[result.cohort_evidence_key],
        traits=[_trait_json(t, ids[t.evidence_key]) for t in result.traits],
        holdout={
            "evidence_id": str(ids[result.holdout.evidence_key]),
            **dataclasses.asdict(result.holdout),
        },
        promising={"evidence_id": str(ids[result.promising.evidence_key]), **promising},
        narrative=_narrative_json(narrative),
        params=dataclasses.asdict(params),
        build_id=build_id,
    )


def _customer_values(
    result: ProfileResult, tenant_id: UUID, profile_id: UUID
) -> list[dict[str, Any]]:
    return [
        {
            "tenant_id": tenant_id,
            "profile_id": profile_id,
            "customer_ref": c.customer_ref,
            "segments": list(c.segments),
            "orders": c.orders,
            "total_spend_cents": c.total_spend_cents,
            "first_purchase_at": c.first_purchase_at,
            "last_purchase_at": c.last_purchase_at,
            "promising_score": c.promising_score,
            "matched_trait_keys": list(c.matched_trait_keys),
            "features": dict(c.features),
        }
        for c in result.customers
    ]


async def build_and_store(
    database: Database,
    principal: Principal,
    dataset_id: UUID,
    *,
    provider: NarrativeProvider,
    decision_model: DecisionModel,
    params: ProfileParams | None = None,
    build_id: UUID | None = None,
    decision_daily_limit: int = 0,
) -> ProfileDetailOut:
    """Build, validate and store a profile, recording the build stage by stage.

    ``build_id`` is the client's id for the build (so it can follow the build
    before posting); a new one is generated when it is not given.
    ``decision_daily_limit`` is the tenant's daily allowance of decision-model
    calls (0 means unlimited); it applies only to a decision-tier model.
    """
    recorder = await start_build(database, principal, dataset_id, build_id or uuid.uuid4())
    counting = CountingDecisionModel(decision_model)
    spent = _SpentCalls()
    # Held from the allowance check until this build's calls are audited.
    limited = decision_model.tier is Tier.DECISION and decision_daily_limit > 0
    try:
        async with decision_budget.spending(database, principal.tenant_id, enabled=limited):
            try:
                return await _run_build(
                    database,
                    principal,
                    dataset_id,
                    recorder,
                    provider=provider,
                    decision_model=counting,
                    params=params or ProfileParams(),
                    decision_daily_limit=decision_daily_limit,
                    spent=spent,
                )
            except BaseException as exc:
                if not spent.audited and counting.calls > 0:
                    with anyio.CancelScope(shield=True):
                        await _audit_failed_build_calls(
                            database, principal, dataset_id, recorder.build_id, counting.calls, exc
                        )
                raise
    except BaseException as exc:
        with anyio.CancelScope(shield=True):
            await recorder.fail(exc, counting.calls)
        raise


@dataclasses.dataclass(slots=True)
class _SpentCalls:
    """Whether the build's decision calls are already in a ``profile.built`` entry."""

    audited: bool = False


async def _audit_failed_build_calls(
    database: Database,
    principal: Principal,
    dataset_id: UUID,
    build_id: UUID,
    calls: int,
    exc: BaseException,
) -> None:
    """Count the calls a failed build spent, in the append-only audit log. Never raises.

    The build row also records them, but a workspace reset deletes builds; the
    audit log is what the daily allowance reads.
    """
    tenant_id = principal.tenant_id
    try:
        async with database.tenant_session(tenant_id) as session:
            await audit.append(
                session,
                tenant_id=tenant_id,
                actor=principal.sub,
                action=decision_budget.FAILED_ACTION,
                resource=f"build:{build_id}",
                detail={
                    "dataset_id": str(dataset_id),
                    "build_id": str(build_id),
                    "decision_calls": calls,
                    "error": short_error(exc),
                },
            )
    except Exception:  # noqa: S110 - the original error is the one worth raising
        pass


async def _run_build(
    database: Database,
    principal: Principal,
    dataset_id: UUID,
    recorder: BuildRecorder,
    *,
    provider: NarrativeProvider,
    decision_model: CountingDecisionModel,
    params: ProfileParams,
    decision_daily_limit: int,
    spent: _SpentCalls,
) -> ProfileDetailOut:
    tenant_id = principal.tenant_id
    recorder.current = "dataset"
    dataset, rows = await _load_rows(database, tenant_id, dataset_id)
    await _record_dataset(recorder, dataset, rows)

    recorder.current = "features"
    result = await anyio.to_thread.run_sync(partial(build_profile, rows, params))
    await _record_analysis(recorder, result, params)

    recorder.current = "narrative"
    profile_id = uuid.uuid4()
    ids = {draft.key: uuid.uuid4() for draft in result.evidence}
    evidence_rows = [
        evidence_row(draft, tenant_id=tenant_id, profile_id=profile_id, evidence_id=ids[draft.key])
        for draft in result.evidence
    ]
    records = [evidence_record(row) for row in evidence_rows]
    if decision_model.tier is Tier.DECISION:
        await _enforce_decision_allowance(
            database,
            principal,
            dataset.id,
            recorder.build_id,
            needed=decision_budget.worst_case_calls(records),
            limit=decision_daily_limit,
        )
    narrative = await _narrate(
        result,
        records,
        provider=provider,
        decision_model=decision_model,
    )
    summary, counts, detail, status = narrative_stage(narrative, decision_model.calls)
    await recorder.stage("narrative", summary, counts, detail, status=status)

    recorder.current = "stored"
    profile = _profile_row(
        tenant_id=tenant_id,
        profile_id=profile_id,
        dataset_id=dataset.id,
        created_by=principal.sub,
        result=result,
        ids=ids,
        narrative=narrative,
        params=params,
        build_id=recorder.build_id,
    )
    async with database.tenant_session(tenant_id) as session:
        # No ORM relationships are mapped, so the unit of work does not order
        # inserts by foreign key: flush the parent first.
        session.add(profile)
        await session.flush()
        session.add_all(evidence_rows)
        await session.flush()
        customers = _customer_values(result, tenant_id, profile_id)
        if customers:
            await session.execute(insert(ProfileCustomer), customers)
        await audit.append(
            session,
            tenant_id=tenant_id,
            actor=principal.sub,
            action="profile.built",
            resource=f"profile:{profile_id}",
            detail={
                "dataset_id": str(dataset.id),
                "status": profile.status,
                "holdout_passed": profile.holdout_passed,
                "promising_method": profile.promising_method,
                "narrative_status": narrative.status.value,
                "build_id": str(recorder.build_id),
                "decision_calls": decision_model.calls,
            },
        )
        out = _detail(profile, dataset.name, evidence_rows)
    spent.audited = True
    await recorder.stage(
        "stored",
        f"Profile stored with status {profile.status}.",
        {
            "profile_id": str(profile_id),
            "profile_status": profile.status,
            "evidence_records": len(evidence_rows),
            "customers_scored": len(customers),
        },
    )
    await recorder.succeed(profile_id, decision_model.calls)
    return out


async def _enforce_decision_allowance(
    database: Database,
    principal: Principal,
    dataset_id: UUID,
    build_id: UUID,
    *,
    needed: int,
    limit: int,
) -> None:
    """Refuse (429) before any model call when the worst case does not fit today's allowance.

    The refusal is audited in its own transaction, so it is kept even though
    the build then fails; the failed ``narrative`` stage carries the message.
    """
    tenant_id = principal.tenant_id
    async with database.tenant_session(tenant_id) as session:
        check = await decision_budget.check_allowance(
            session, tenant_id, needed=needed, limit=limit
        )
        if check.allowed:
            return
        await audit.append(
            session,
            tenant_id=tenant_id,
            actor=principal.sub,
            action=decision_budget.REFUSED_ACTION,
            resource=f"build:{build_id}",
            detail={"dataset_id": str(dataset_id), "build_id": str(build_id), **check.detail()},
        )
    raise check.refusal()


async def _record_dataset(
    recorder: BuildRecorder, dataset: Dataset, rows: Sequence[TransactionRow]
) -> None:
    gate = gate_counts(dataset.gate_report)
    await recorder.stage(
        "dataset",
        f"Read {len(rows)} rows for {dataset.customer_count} customers; "
        f"the privacy gate recorded {gate['gate_findings']} findings.",
        {
            "rows": len(rows),
            "customers": dataset.customer_count,
            "period_start": dataset.period_start,
            "period_end": dataset.period_end,
            **gate,
        },
    )


async def _record_analysis(
    recorder: BuildRecorder, result: ProfileResult, params: ProfileParams
) -> None:
    """The features, cohort, traits, holdout and model-versus-rule stages, in order."""
    await recorder.stage(
        "features",
        f"Profiled {result.total_customers} customers on history before the cutoff.",
        {
            "customers_profiled": result.total_customers,
            "customers_scored": len(result.customers),
            "observation_start": result.observation_start,
            "cutoff": result.cutoff,
            "holdout_end": result.holdout_end,
        },
    )
    recorder.current = "cohort"
    await recorder.stage(
        "cohort",
        f"{result.valuable_customers} of {result.total_customers} customers are most valuable.",
        {
            "valuable_customers": result.valuable_customers,
            "total_customers": result.total_customers,
        },
        {"definition": result.cohort_definition},
    )
    recorder.current = "traits"
    suppressed = sum(1 for t in result.traits if t.suppressed)
    kept = len(result.traits) - suppressed
    await recorder.stage(
        "traits",
        f"Tested {len(result.traits)} traits: {kept} kept, "
        f"{suppressed} withheld for groups under {params.min_cell}.",
        {
            "tested": len(result.traits),
            "kept": kept,
            "suppressed_small_groups": suppressed,
            "min_group_size": params.min_cell,
        },
    )
    recorder.current = "holdout"
    holdout = result.holdout
    await recorder.stage(
        "holdout",
        f"Holdout lift {holdout.value:.2f} against {holdout.threshold:.2f}: "
        + ("passed." if holdout.passed else "did not pass."),
        {
            "passed": holdout.passed,
            "lift": holdout.value,
            "threshold": holdout.threshold,
            "matched_customers": holdout.matched_customers,
            "outcome_rate_matched": holdout.outcome_rate_matched,
            "outcome_rate_all": holdout.outcome_rate_all,
        },
    )
    recorder.current = "model_vs_rule"
    promising = result.promising
    learned = promising.method is PromisingMethod.LEARNED
    await recorder.stage(
        "model_vs_rule",
        "The fitted model beat the rule by the margin; it is used."
        if learned
        else "The fitted model did not beat the rule by the margin; the rule is used.",
        {
            "method": promising.method.value,
            "model_score": promising.challenger_precision_at_k,
            "rule_score": promising.baseline_precision_at_k,
            "required_margin": promising.margin_required,
            "k": promising.k,
            "evaluated_customers": promising.evaluated_customers,
        },
        {
            "model": promising.challenger_name,
            "rule": promising.baseline_name,
            "reason": promising.reason,
        },
    )


# --- reading ----------------------------------------------------------------


def _summary_fields(profile: Profile, dataset_name: str) -> dict[str, Any]:
    return {
        "id": profile.id,
        "dataset_id": profile.dataset_id,
        "dataset_name": dataset_name,
        "status": profile.status,
        "created_at": profile.created_at,
        "created_by": profile.created_by,
        "published_at": profile.published_at,
        "published_by": profile.published_by,
        "holdout_passed": profile.holdout_passed,
        "promising_method": profile.promising_method,
    }


def _trait_out(trait: Mapping[str, Any]) -> dict[str, Any]:
    suppressed = bool(trait["suppressed"])

    def shown(name: str) -> Any:
        return None if suppressed else trait[name]

    return {
        "evidence_id": trait["evidence_id"],
        "key": trait["key"],
        "label": trait["label"],
        "share_valuable": shown("share_valuable"),
        "share_all": shown("share_all"),
        "lift": shown("lift"),
        "n_valuable": shown("n_valuable"),
        "n_all": shown("n_all"),
        "suppressed": suppressed,
        "provenance": provenance_out(TRAIT_PROVENANCE),
    }


def _detail(profile: Profile, dataset_name: str, evidence: Sequence[Evidence]) -> ProfileDetailOut:
    holdout, promising = profile.holdout, profile.promising
    return ProfileDetailOut.model_validate(
        {
            **_summary_fields(profile, dataset_name),
            "windows": {
                "observation_start": profile.observation_start,
                "cutoff": profile.cutoff,
                "holdout_end": profile.holdout_end,
            },
            "cohort": {
                "total_customers": profile.total_customers,
                "valuable_customers": profile.valuable_customers,
                "definition": profile.cohort_definition,
                "evidence_id": profile.cohort_evidence_id,
                "provenance": provenance_out(COHORT_PROVENANCE),
            },
            "traits": [_trait_out(t) for t in profile.traits],
            "holdout": {
                "passed": holdout["passed"],
                "metric": "lift",
                "value": holdout["value"],
                "threshold": holdout["threshold"],
                "matched_customers": holdout["matched_customers"],
                "outcome_rate_matched": holdout["outcome_rate_matched"],
                "outcome_rate_all": holdout["outcome_rate_all"],
                "evidence_id": holdout["evidence_id"],
                "provenance": provenance_out(HOLDOUT_PROVENANCE),
            },
            "promising": {
                "method": promising["method"],
                "reason": promising["reason"],
                "k": promising["k"],
                "evaluated_customers": promising["evaluated_customers"],
                "margin_required": promising["margin_required"],
                "baseline": {
                    "name": promising["baseline_name"],
                    "precision_at_k": promising["baseline_precision_at_k"],
                },
                "challenger": {
                    "name": promising["challenger_name"],
                    "precision_at_k": promising["challenger_precision_at_k"],
                    "brier": promising["challenger_brier"],
                },
                "evidence_id": promising["evidence_id"],
                "provenance": provenance_out(
                    promising_provenance(profile.promising_method, promising)
                ),
            },
            "narrative": profile.narrative,
            "evidence": evidence_list(evidence),
            "build_id": profile.build_id,
        }
    )


async def get_profile_row(
    session: AsyncSession, tenant_id: UUID, profile_id: UUID, *, for_update: bool = False
) -> tuple[Profile, str]:
    query = (
        select(Profile, Dataset.name)
        .join(
            Dataset,
            (Dataset.tenant_id == Profile.tenant_id) & (Dataset.id == Profile.dataset_id),
        )
        .where(Profile.tenant_id == tenant_id, Profile.id == profile_id)
    )
    if for_update:
        query = query.with_for_update(of=Profile)
    row = (await session.execute(query)).first()
    if row is None:
        raise NotFoundError("Profile not found.")
    profile, dataset_name = row
    return profile, dataset_name


async def load_evidence(session: AsyncSession, tenant_id: UUID, profile_id: UUID) -> list[Evidence]:
    rows = await session.scalars(
        select(Evidence)
        .where(Evidence.tenant_id == tenant_id, Evidence.profile_id == profile_id)
        .order_by(Evidence.key)
    )
    return list(rows)


async def get_profile_detail(
    session: AsyncSession, principal: Principal, profile_id: UUID
) -> ProfileDetailOut:
    tenant_id = principal.tenant_id
    profile, dataset_name = await get_profile_row(session, tenant_id, profile_id)
    evidence = await load_evidence(session, tenant_id, profile_id)
    await audit.append(
        session,
        tenant_id=tenant_id,
        actor=principal.sub,
        action="profile.read",
        resource=f"profile:{profile_id}",
    )
    return _detail(profile, dataset_name, evidence)


async def list_profiles(session: AsyncSession, tenant_id: UUID) -> list[ProfileSummaryOut]:
    result = await session.execute(
        select(Profile, Dataset.name)
        .join(
            Dataset,
            (Dataset.tenant_id == Profile.tenant_id) & (Dataset.id == Profile.dataset_id),
        )
        .where(Profile.tenant_id == tenant_id)
        .order_by(Profile.created_at.desc(), Profile.id)
    )
    return [
        ProfileSummaryOut.model_validate(_summary_fields(profile, name)) for profile, name in result
    ]


async def latest_profile_id_for_dataset(
    session: AsyncSession, tenant_id: UUID, dataset_id: UUID
) -> UUID | None:
    found: UUID | None = await session.scalar(
        select(Profile.id)
        .where(Profile.tenant_id == tenant_id, Profile.dataset_id == dataset_id)
        .order_by(Profile.created_at.desc())
        .limit(1)
    )
    return found


async def publish(
    session: AsyncSession, principal: Principal, profile_id: UUID
) -> ProfileDetailOut:
    tenant_id = principal.tenant_id
    profile, dataset_name = await get_profile_row(session, tenant_id, profile_id, for_update=True)
    if profile.status != "validated":
        raise ConflictError(
            f"Only a validated profile can be published (status: {profile.status})."
        )
    profile.status = "published"
    profile.published_at = datetime.now(UTC)
    profile.published_by = principal.sub
    await audit.append(
        session,
        tenant_id=tenant_id,
        actor=principal.sub,
        action="profile.published",
        resource=f"profile:{profile_id}",
    )
    return _detail(profile, dataset_name, await load_evidence(session, tenant_id, profile_id))
