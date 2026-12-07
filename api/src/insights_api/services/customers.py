"""Scored customers of a profile: the list, and one customer with cited evidence."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from insights_api.analytics import customer_insight
from insights_api.analytics.insight import counts_toward_fit
from insights_api.auth import Principal
from insights_api.contracts import CustomerScore, TraitResult
from insights_api.errors import NotFoundError
from insights_api.models import Profile, ProfileCustomer, Transaction
from insights_api.schemas import CustomerDetailOut, CustomerList, CustomerSummaryOut
from insights_api.services import audit
from insights_api.services.evidence import evidence_out, provenance_out
from insights_api.services.profiles import get_profile_row, load_evidence, promising_provenance

Segment = Literal["all", "valuable", "promising"]
RECENT_TRANSACTIONS = 50


async def resolve_profile_id(
    session: AsyncSession, tenant_id: UUID, profile_id: UUID | None
) -> UUID:
    """The requested profile, else the newest published one, else the newest."""
    if profile_id is not None:
        return profile_id
    found: UUID | None = await session.scalar(
        select(Profile.id)
        .where(Profile.tenant_id == tenant_id)
        .order_by((Profile.status == "published").desc(), Profile.created_at.desc())
        .limit(1)
    )
    if found is None:
        raise NotFoundError("No profile has been built yet.")
    return found


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _fit_keys(profile: Profile) -> frozenset[str]:
    """Keys of the traits a profile-fit count may include (see ``counts_toward_fit``)."""
    return frozenset(t.key for t in _trait_results(profile.traits) if counts_toward_fit(t))


def _summary_fields(row: ProfileCustomer, fit_keys: frozenset[str]) -> dict[str, Any]:
    return {
        "customer_ref": row.customer_ref,
        "segments": row.segments,
        "orders": row.orders,
        "total_spend_cents": row.total_spend_cents,
        "last_purchase_at": row.last_purchase_at,
        "promising_score": row.promising_score,
        "matched_traits": sum(1 for key in row.matched_trait_keys if key in fit_keys),
    }


async def list_customers(
    session: AsyncSession,
    tenant_id: UUID,
    *,
    profile_id: UUID | None,
    q: str | None,
    segment: Segment,
    limit: int,
    offset: int,
) -> CustomerList:
    resolved = await resolve_profile_id(session, tenant_id, profile_id)
    profile, _ = await get_profile_row(session, tenant_id, resolved)  # 404 if not visible
    fit_keys = _fit_keys(profile)

    def filtered(query: Select[Any]) -> Select[Any]:
        query = query.where(
            ProfileCustomer.tenant_id == tenant_id, ProfileCustomer.profile_id == resolved
        )
        if q:
            query = query.where(
                ProfileCustomer.customer_ref.ilike(f"%{_escape_like(q)}%", escape="\\")
            )
        if segment != "all":
            query = query.where(ProfileCustomer.segments.contains([segment]))
        return query

    total = await session.scalar(filtered(select(func.count()).select_from(ProfileCustomer)))
    rows = await session.scalars(
        filtered(select(ProfileCustomer))
        .order_by(ProfileCustomer.total_spend_cents.desc(), ProfileCustomer.customer_ref)
        .limit(limit)
        .offset(offset)
    )
    return CustomerList(
        items=[CustomerSummaryOut.model_validate(_summary_fields(r, fit_keys)) for r in rows],
        total=int(total or 0),
        limit=limit,
        offset=offset,
        profile_id=resolved,
    )


def _trait_results(traits: list[dict[str, Any]]) -> list[TraitResult]:
    fields = TraitResult.__dataclass_fields__
    return [TraitResult(**{k: v for k, v in t.items() if k in fields}) for t in traits]


def _customer_score(row: ProfileCustomer) -> CustomerScore:
    return CustomerScore(
        customer_ref=row.customer_ref,
        segments=tuple(row.segments),
        orders=row.orders,
        total_spend_cents=row.total_spend_cents,
        first_purchase_at=row.first_purchase_at,
        last_purchase_at=row.last_purchase_at,
        promising_score=row.promising_score,
        matched_trait_keys=tuple(row.matched_trait_keys),
        features=row.features,
    )


async def get_customer(
    session: AsyncSession, principal: Principal, customer_ref: str, *, profile_id: UUID | None
) -> CustomerDetailOut:
    tenant_id = principal.tenant_id
    resolved = await resolve_profile_id(session, tenant_id, profile_id)
    profile, _ = await get_profile_row(session, tenant_id, resolved)
    row: ProfileCustomer | None = await session.scalar(
        select(ProfileCustomer).where(
            ProfileCustomer.tenant_id == tenant_id,
            ProfileCustomer.profile_id == resolved,
            ProfileCustomer.customer_ref == customer_ref,
        )
    )
    if row is None:
        raise NotFoundError("Customer not found.")

    insight = customer_insight(_customer_score(row), _trait_results(profile.traits))
    evidence_by_key = {e.key: e for e in await load_evidence(session, tenant_id, resolved)}
    claims = [
        {
            "text": claim.text,
            "evidence_ids": [evidence_by_key[k].id for k in claim.evidence_keys],
        }
        for claim in insight.claims
    ]
    cited_keys = dict.fromkeys(k for claim in insight.claims for k in claim.evidence_keys)
    transactions = await session.scalars(
        select(Transaction)
        .where(
            Transaction.tenant_id == tenant_id,
            Transaction.dataset_id == profile.dataset_id,
            Transaction.customer_ref == customer_ref,
        )
        .order_by(Transaction.occurred_at.desc(), Transaction.id)
        .limit(RECENT_TRANSACTIONS)
    )
    await audit.append(
        session,
        tenant_id=tenant_id,
        actor=principal.sub,
        action="customer.read",
        resource=f"customer:{resolved}/{customer_ref}",
    )
    return CustomerDetailOut.model_validate(
        {
            **_summary_fields(row, _fit_keys(profile)),
            "profile_id": resolved,
            "first_purchase_at": row.first_purchase_at,
            "features": row.features,
            "insight": {
                "score": insight.score,
                "band": insight.band,
                "claims": claims,
                "cited_evidence": [evidence_out(evidence_by_key[k]) for k in cited_keys],
                "provenance": provenance_out(insight.provenance),
            },
            "promising": {
                "score": row.promising_score,
                "method": profile.promising_method,
                "provenance": provenance_out(
                    promising_provenance(profile.promising_method, profile.promising)
                ),
            },
            "transactions": [
                {
                    "id": t.id,
                    "occurred_at": t.occurred_at,
                    "amount_cents": t.amount_cents,
                    "category": t.category,
                    "channel": t.channel,
                }
                for t in transactions
            ],
        }
    )
