"""Build record: one row per profile build and its append-only stage log.

``builds`` and ``build_stages`` are tenant-scoped like every working table in
0001: ENABLE and FORCE row-level security with the same ``tenant_isolation``
policy. The runtime role may change a build row (its status moves from running
to succeeded or failed) but may only add stages, never change one.
``profiles.build_id`` records which build produced a profile; it has no
foreign key, so a profile outlives the record of how it was built.

Revision ID: 0002_build_record
Revises: 0001_initial
Create Date: 2026-12-05
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision: str = "0002_build_record"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_GROUP = "insights_app"
CURRENT_TENANT = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
NEW_TABLES = ("builds", "build_stages")

TS = sa.DateTime(timezone=True)


def _tenant_column() -> sa.Column[Any]:
    return sa.Column("tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id"), nullable=False)


def _create_tables() -> None:
    op.create_table(
        "builds",
        _tenant_column(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dataset_id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid()),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("finished_at", TS),
        sa.Column("started_by", sa.Text(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("decision_calls", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.PrimaryKeyConstraint("tenant_id", "id"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "dataset_id"],
            ["datasets.tenant_id", "datasets.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="ck_builds_status"),
    )
    op.create_index("ix_builds_tenant_id_started_at", "builds", ["tenant_id", "started_at"])

    op.create_table(
        "build_stages",
        _tenant_column(),
        sa.Column("build_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False, autoincrement=False),
        sa.Column("at", TS, nullable=False),
        sa.Column("stage", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("counts", pg.JSONB(), nullable=False),
        sa.Column("detail", pg.JSONB(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "build_id", "seq"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "build_id"],
            ["builds.tenant_id", "builds.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("status IN ('ok', 'failed', 'skipped')", name="ck_build_stages_status"),
    )

    op.add_column("profiles", sa.Column("build_id", sa.Uuid(), nullable=True))


def _enable_row_level_security(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table} "
        f"USING (tenant_id = {CURRENT_TENANT}) "
        f"WITH CHECK (tenant_id = {CURRENT_TENANT})"
    )


def _grant_privileges() -> None:
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON builds TO {APP_GROUP}")
    # Append-only: stages are added as a build runs and removed only with their build.
    op.execute(f"GRANT SELECT, INSERT, DELETE ON build_stages TO {APP_GROUP}")


def upgrade() -> None:
    _create_tables()
    for table in NEW_TABLES:
        _enable_row_level_security(table)
    _grant_privileges()


def downgrade() -> None:
    op.drop_column("profiles", "build_id")
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
