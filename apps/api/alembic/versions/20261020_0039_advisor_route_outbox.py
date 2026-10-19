"""Private advisor route outbox and auditable provider-call reservations.

Revision ID: 20261020_0039
Revises: 20261019_0038
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261020_0039"
down_revision: str | None = "20261019_0038"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    matches = [
        item["name"]
        for item in sa.inspect(op.get_bind()).get_unique_constraints(
            "commute_route_cache"
        )
        if item["column_names"] == ["cache_key"]
    ]
    if len(matches) != 1:
        raise RuntimeError("expected one active route-cache identity constraint")
    op.drop_constraint(matches[0], "commute_route_cache", type_="unique")
    op.create_index("ix_commute_route_cache_key", "commute_route_cache", ["cache_key"])
    op.add_column(
        "route_provider_health",
        sa.Column(
            "call_budget_state",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_table(
        "advisor_route_batches",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column(
            "task_id",
            sa.UUID(),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workflow_run_id",
            sa.UUID(),
            sa.ForeignKey("rental_workflow_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.CHAR(64), nullable=False),
        sa.Column("preference_revision", sa.Integer(), nullable=False),
        sa.Column("catalog_revision", sa.Text(), nullable=False),
        sa.Column(
            "destination_id",
            sa.UUID(),
            sa.ForeignKey("commute_destinations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("destination_revision", sa.Integer(), nullable=False),
        sa.Column("query", postgresql.JSONB(), nullable=False),
        sa.Column("pool", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "snapshot_id",
            sa.UUID(),
            sa.ForeignKey("rental_recommendation_snapshots.id", ondelete="SET NULL"),
        ),
        sa.Column("failure_code", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("purge_after", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "user_id", "task_id", "idempotency_key", name="uq_advisor_route_request"
        ),
        sa.CheckConstraint(
            "preference_revision >= 0 AND destination_revision >= 1",
            name="ck_advisor_route_revisions",
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','completed','failed','stale')",
            name="ck_advisor_route_batch_status",
        ),
    )
    op.create_index(
        "ix_advisor_route_owner_task",
        "advisor_route_batches",
        ["user_id", "task_id", "created_at"],
    )
    op.create_table(
        "advisor_enrichment_outbox",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column(
            "batch_id",
            sa.UUID(),
            sa.ForeignKey("advisor_route_batches.id", ondelete="CASCADE"),
        ),
        sa.Column(
            "listing_id", sa.UUID(), sa.ForeignKey("listings.id", ondelete="CASCADE")
        ),
        sa.Column(
            "property_id", sa.UUID(), sa.ForeignKey("properties.id", ondelete="CASCADE")
        ),
        sa.Column("identity_key", sa.CHAR(64), nullable=False, unique=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_owner", sa.Text()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error_code", sa.Text()),
        sa.Column(
            "cache_id",
            sa.UUID(),
            sa.ForeignKey("commute_route_cache.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('route','geo','poi')", name="ck_advisor_enrichment_kind"
        ),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','stale') AND attempts BETWEEN 0 AND 3",
            name="ck_advisor_enrichment_status",
        ),
    )
    op.create_index(
        "ix_advisor_enrichment_claim",
        "advisor_enrichment_outbox",
        ["kind", "status", "available_at"],
    )
    op.create_table(
        "route_provider_calls",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column(
            "task_id",
            sa.UUID(),
            sa.ForeignKey("user_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            sa.UUID(),
            sa.ForeignKey("advisor_enrichment_outbox.id", ondelete="SET NULL"),
        ),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("reserved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("reason_code", sa.Text()),
    )
    op.create_index(
        "ix_route_provider_call_budget",
        "route_provider_calls",
        ["provider", "reserved_at"],
    )
    op.create_index(
        "ix_route_provider_call_task",
        "route_provider_calls",
        ["task_id", "reserved_at"],
    )
    for table in (
        "advisor_route_batches",
        "advisor_enrichment_outbox",
        "route_provider_calls",
    ):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        for role in ("anon", "authenticated"):
            if op.get_bind().scalar(
                sa.text("SELECT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=:role)"),
                {"role": role},
            ):
                op.execute(f"REVOKE ALL ON {table} FROM {role}")


def downgrade() -> None:
    if op.get_bind().scalar(
        sa.text(
            "SELECT EXISTS(SELECT cache_key FROM commute_route_cache GROUP BY cache_key HAVING count(*) > 1)"
        )
    ):
        raise RuntimeError("refusing to discard refreshed route evidence history")
    for table in (
        "route_provider_calls",
        "advisor_enrichment_outbox",
        "advisor_route_batches",
    ):
        if op.get_bind().scalar(sa.text(f"SELECT EXISTS(SELECT 1 FROM {table})")):
            raise RuntimeError("refusing to discard private route/workflow evidence")
    op.drop_table("route_provider_calls")
    op.drop_table("advisor_enrichment_outbox")
    op.drop_table("advisor_route_batches")
    op.drop_column("route_provider_health", "call_budget_state")
    op.drop_index("ix_commute_route_cache_key", table_name="commute_route_cache")
    op.create_unique_constraint(
        "commute_route_cache_cache_key_key", "commute_route_cache", ["cache_key"]
    )
