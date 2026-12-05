"""SQLAlchemy models. The schema itself (RLS, policies, grants) lives in the migration.

Every tenant-scoped table leads its primary key with ``tenant_id`` and child
tables reference parents by ``(tenant_id, id)``, so a row can never point at a
parent that belongs to another tenant, whatever the application does.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Timestamp = DateTime(timezone=True)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _tenant_fk() -> Mapped[UUID]:
    return mapped_column(ForeignKey("tenants.id"), primary_key=True)


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp, server_default=text("now()"))


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint("status IN ('accepted', 'rejected')", name="status"),
        Index("ix_datasets_tenant_id_created_at", "tenant_id", "created_at"),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    id: Mapped[UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    row_count: Mapped[int] = mapped_column(Integer)
    customer_count: Mapped[int] = mapped_column(Integer)
    period_start: Mapped[datetime | None] = mapped_column(Timestamp)
    period_end: Mapped[datetime | None] = mapped_column(Timestamp)
    sha256: Mapped[str] = mapped_column(Text)
    uploaded_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp)
    gate_report: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "dataset_id"],
            ["datasets.tenant_id", "datasets.id"],
            ondelete="CASCADE",
        ),
        Index(
            "ix_transactions_dataset_customer",
            "tenant_id",
            "dataset_id",
            "customer_ref",
            "occurred_at",
        ),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=text("gen_random_uuid()"))
    dataset_id: Mapped[UUID]
    customer_ref: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(Timestamp)
    amount_cents: Mapped[int] = mapped_column(BigInteger)
    category: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(Text)


class Profile(Base):
    """One run of the pipeline. Nested results the API returns as-is are JSONB."""

    __tablename__ = "profiles"
    __table_args__ = (
        ForeignKeyConstraint(["tenant_id", "dataset_id"], ["datasets.tenant_id", "datasets.id"]),
        CheckConstraint("status IN ('validated', 'failed_validation', 'published')", name="status"),
        CheckConstraint("promising_method IN ('learned', 'computed')", name="promising_method"),
        Index("ix_profiles_tenant_id_created_at", "tenant_id", "created_at"),
        Index("ix_profiles_tenant_id_dataset_id", "tenant_id", "dataset_id"),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    id: Mapped[UUID] = mapped_column(primary_key=True)
    dataset_id: Mapped[UUID]
    status: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(Timestamp)
    created_by: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(Timestamp)
    published_by: Mapped[str | None] = mapped_column(Text)
    holdout_passed: Mapped[bool] = mapped_column(Boolean)
    promising_method: Mapped[str] = mapped_column(Text)
    observation_start: Mapped[datetime] = mapped_column(Timestamp)
    cutoff: Mapped[datetime] = mapped_column(Timestamp)
    holdout_end: Mapped[datetime] = mapped_column(Timestamp)
    total_customers: Mapped[int] = mapped_column(Integer)
    valuable_customers: Mapped[int] = mapped_column(Integer)
    cohort_definition: Mapped[str] = mapped_column(Text)
    cohort_evidence_id: Mapped[UUID]
    traits: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    holdout: Mapped[dict[str, Any]] = mapped_column(JSONB)
    promising: Mapped[dict[str, Any]] = mapped_column(JSONB)
    narrative: Mapped[dict[str, Any]] = mapped_column(JSONB)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The build that produced this profile; no foreign key, the record may be gone.
    build_id: Mapped[UUID | None] = mapped_column(default=None)


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "profile_id"], ["profiles.tenant_id", "profiles.id"], ondelete="CASCADE"
        ),
        CheckConstraint("kind IN ('cohort', 'trait', 'holdout', 'model_comparison')", name="kind"),
        UniqueConstraint("tenant_id", "profile_id", "key"),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    id: Mapped[UUID] = mapped_column(primary_key=True)
    profile_id: Mapped[UUID]
    key: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    values: Mapped[dict[str, Any]] = mapped_column(JSONB)
    n: Mapped[int | None] = mapped_column(Integer)
    suppressed: Mapped[bool] = mapped_column(Boolean)


class ProfileCustomer(Base):
    __tablename__ = "profile_customers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "profile_id"], ["profiles.tenant_id", "profiles.id"], ondelete="CASCADE"
        ),
        Index("ix_profile_customers_spend", "tenant_id", "profile_id", "total_spend_cents"),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    profile_id: Mapped[UUID] = mapped_column(primary_key=True)
    customer_ref: Mapped[str] = mapped_column(Text, primary_key=True)
    segments: Mapped[list[str]] = mapped_column(ARRAY(Text))
    orders: Mapped[int] = mapped_column(Integer)
    total_spend_cents: Mapped[int] = mapped_column(BigInteger)
    first_purchase_at: Mapped[datetime] = mapped_column(Timestamp)
    last_purchase_at: Mapped[datetime] = mapped_column(Timestamp)
    promising_score: Mapped[float | None] = mapped_column(Float)
    matched_trait_keys: Mapped[list[str]] = mapped_column(ARRAY(Text))
    features: Mapped[dict[str, Any]] = mapped_column(JSONB)


class Build(Base):
    """One profile build. Its stages are stored as they complete, so it can be followed live."""

    __tablename__ = "builds"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "dataset_id"], ["datasets.tenant_id", "datasets.id"], ondelete="CASCADE"
        ),
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="status"),
        Index("ix_builds_tenant_id_started_at", "tenant_id", "started_at"),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    id: Mapped[UUID] = mapped_column(primary_key=True)
    dataset_id: Mapped[UUID]
    profile_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(Timestamp)
    finished_at: Mapped[datetime | None] = mapped_column(Timestamp)
    started_by: Mapped[str] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    decision_calls: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)


class BuildStage(Base):
    """Append-only: the runtime role may INSERT and SELECT stages, never UPDATE them."""

    __tablename__ = "build_stages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "build_id"], ["builds.tenant_id", "builds.id"], ondelete="CASCADE"
        ),
        CheckConstraint("status IN ('ok', 'failed', 'skipped')", name="status"),
    )

    tenant_id: Mapped[UUID] = _tenant_fk()
    build_id: Mapped[UUID] = mapped_column(primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    at: Mapped[datetime] = mapped_column(Timestamp)
    stage: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text)
    counts: Mapped[dict[str, Any]] = mapped_column(JSONB)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB)


class AuditEntry(Base):
    """Append-only, hash-chained per tenant. The runtime role may only SELECT and INSERT."""

    __tablename__ = "audit_log"

    tenant_id: Mapped[UUID] = _tenant_fk()
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    at: Mapped[datetime] = mapped_column(Timestamp)
    actor: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    resource: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB)
    prev_hash: Mapped[str] = mapped_column(Text)
    hash: Mapped[str] = mapped_column(Text)
