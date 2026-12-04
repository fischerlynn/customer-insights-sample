"""Initial schema: tenants, datasets, transactions, profiles, evidence, customers, audit log.

Every tenant-scoped table gets ENABLE and FORCE row-level security (FORCE so
that even the owning role is filtered) and one policy for all commands that
compares the row's tenant with the transaction-local ``app.tenant_id``
setting. With no tenant set, the comparison is with NULL and no row matches.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-04
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_GROUP = "insights_app"
CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
WORKING_TABLES = ("datasets", "transactions", "profiles", "evidence", "profile_customers")
TENANT_TABLES = (*WORKING_TABLES, "audit_log")

TS = sa.DateTime(timezone=True)


def _tenant_column() -> sa.Column[Any]:
    return sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False)


def _create_tables() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slug", sa.Text(), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("created_at", TS, nullable=False, server_default=sa.text("now()")),
    )
    op.create_table(
        "datasets",
        _tenant_column(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("customer_count", sa.Integer(), nullable=False),
        sa.Column("period_start", TS),
        sa.Column("period_end", TS),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("uploaded_by", sa.Text(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("gate_report", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.CheckConstraint("status IN ('accepted', 'rejected')", name="ck_datasets_status"),
    )
    op.create_index("ix_datasets_tenant_id_created_at", "datasets", ["tenant_id", "created_at"])

    op.create_table(
        "transactions",
        _tenant_column(),
        sa.Column("id", sa.Uuid(), nullable=False, server_default=sa.text("gen_random_uuid()")),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("customer_ref", sa.Text(), nullable=False),
        sa.Column("occurred_at", TS, nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("channel", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "dataset_id"],
            ["datasets.tenant_id", "datasets.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_transactions_dataset_customer",
        "transactions",
        ["tenant_id", "dataset_id", "customer_ref", "occurred_at"],
    )

    op.create_table(
        "profiles",
        _tenant_column(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        sa.Column("published_at", TS),
        sa.Column("published_by", sa.Text()),
        sa.Column("holdout_passed", sa.Boolean(), nullable=False),
        sa.Column("promising_method", sa.Text(), nullable=False),
        sa.Column("observation_start", TS, nullable=False),
        sa.Column("cutoff", TS, nullable=False),
        sa.Column("holdout_end", TS, nullable=False),
        sa.Column("total_customers", sa.Integer(), nullable=False),
        sa.Column("valuable_customers", sa.Integer(), nullable=False),
        sa.Column("cohort_definition", sa.Text(), nullable=False),
        sa.Column("cohort_evidence_id", sa.Uuid(), nullable=False),
        sa.Column("traits", pg.JSONB(), nullable=False),
        sa.Column("holdout", pg.JSONB(), nullable=False),
        sa.Column("promising", pg.JSONB(), nullable=False),
        sa.Column("narrative", pg.JSONB(), nullable=False),
        sa.Column("params", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.ForeignKeyConstraint(["tenant_id", "dataset_id"], ["datasets.tenant_id", "datasets.id"]),
        sa.CheckConstraint(
            "status IN ('validated', 'failed_validation', 'published')", name="ck_profiles_status"
        ),
        sa.CheckConstraint(
            "promising_method IN ('learned', 'computed')", name="ck_profiles_promising_method"
        ),
    )
    op.create_index("ix_profiles_tenant_id_created_at", "profiles", ["tenant_id", "created_at"])
    op.create_index("ix_profiles_tenant_id_dataset_id", "profiles", ["tenant_id", "dataset_id"])

    op.create_table(
        "evidence",
        _tenant_column(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("values", pg.JSONB(), nullable=False),
        sa.Column("n", sa.Integer()),
        sa.Column("suppressed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            ["profiles.tenant_id", "profiles.id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("tenant_id", "profile_id", "key"),
        sa.CheckConstraint(
            "kind IN ('cohort', 'trait', 'holdout', 'model_comparison')", name="ck_evidence_kind"
        ),
    )

    op.create_table(
        "profile_customers",
        _tenant_column(),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("customer_ref", sa.Text(), nullable=False),
        sa.Column("segments", pg.ARRAY(sa.Text()), nullable=False),
        sa.Column("orders", sa.Integer(), nullable=False),
        sa.Column("total_spend_cents", sa.BigInteger(), nullable=False),
        sa.Column("first_purchase_at", TS, nullable=False),
        sa.Column("last_purchase_at", TS, nullable=False),
        sa.Column("promising_score", sa.Float()),
        sa.Column("matched_trait_keys", pg.ARRAY(sa.Text()), nullable=False),
        sa.Column("features", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "profile_id", "customer_ref"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "profile_id"],
            ["profiles.tenant_id", "profiles.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_profile_customers_spend",
        "profile_customers",
        ["tenant_id", "profile_id", "total_spend_cents"],
    )

    op.create_table(
        "audit_log",
        _tenant_column(),
        sa.Column("seq", sa.BigInteger(), nullable=False, autoincrement=False),
        sa.Column("at", TS, nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("resource", sa.Text(), nullable=False),
        sa.Column("detail", pg.JSONB(), nullable=False),
        sa.Column("prev_hash", sa.Text(), nullable=False),
        sa.Column("hash", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "seq"),
    )


def _enable_row_level_security(table: str, tenant_column: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING ({tenant_column} = {CURRENT_TENANT}) "
        f"WITH CHECK ({tenant_column} = {CURRENT_TENANT})"
    )


def _grant_privileges() -> None:
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_GROUP}")
    op.execute(f"GRANT SELECT ON tenants TO {APP_GROUP}")
    op.execute(
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(WORKING_TABLES)} TO {APP_GROUP}"
    )
    # Append-only: the runtime role can add entries but never change or remove them.
    op.execute(f"GRANT SELECT, INSERT ON audit_log TO {APP_GROUP}")


def upgrade() -> None:
    _create_tables()
    _enable_row_level_security("tenants", "id")
    for table in TENANT_TABLES:
        _enable_row_level_security(table, "tenant_id")
    _grant_privileges()


def downgrade() -> None:
    for table in reversed(("tenants", *TENANT_TABLES)):
        op.drop_table(table)
