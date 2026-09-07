"""Add isolated acquisition staging and durable job coordination.

Revision ID: 20260907_0005
Revises: 20260826_0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260907_0005"
down_revision: str | None = "20260826_0004"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
JSON = postgresql.JSONB()


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.create_table(
        "acquisition_sources",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("adapter_key", sa.Text(), nullable=False),
        sa.Column("allowed_domain", sa.Text(), nullable=False),
        sa.Column("configuration", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        *_timestamps(),
        sa.UniqueConstraint("adapter_key", "name", name="uq_acquisition_sources_adapter_name"),
        sa.CheckConstraint("allowed_domain = lower(allowed_domain) AND allowed_domain !~ '[/@: ]'", name="ck_acquisition_sources_domain"),
    )
    op.create_table(
        "acquisition_jobs",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="queued"),
        sa.Column("source_snapshot", JSON, nullable=False),
        sa.Column("parameters", JSON, nullable=False),
        sa.Column("checkpoint", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("lease_owner", sa.Text()),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True)),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error_code", sa.Text()),
        sa.Column("last_error_detail", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        *_timestamps(),
        sa.ForeignKeyConstraint(["source_id"], ["acquisition_sources.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('queued','running','paused','retryable','completed','failed','cancelled')", name="ck_acquisition_jobs_status"),
        sa.CheckConstraint("(lease_owner IS NULL) = (lease_expires_at IS NULL)", name="ck_acquisition_jobs_lease"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_acquisition_jobs_attempts"),
    )
    op.create_index("ix_acquisition_jobs_claim", "acquisition_jobs", ["status", "lease_expires_at", "created_at"])
    op.create_table(
        "acquisition_job_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("job_id", UUID, nullable=False),
        sa.Column("event_type", sa.Text(), nullable=False),
        sa.Column("payload", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["job_id"], ["acquisition_jobs.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_acquisition_job_events_job", "acquisition_job_events", ["job_id", "id"])
    op.create_table(
        "acquisition_items",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source_id", UUID, nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("latest_revision_id", UUID),
        sa.Column("review_status", sa.Text(), nullable=False, server_default="pending_review"),
        sa.Column("review_reason", sa.Text()),
        sa.Column("consecutive_missing_runs", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_seen_job_id", UUID),
        *_timestamps(),
        sa.ForeignKeyConstraint(["source_id"], ["acquisition_sources.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["last_seen_job_id"], ["acquisition_jobs.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("source_id", "external_id", name="uq_acquisition_items_source_external"),
        sa.CheckConstraint("review_status IN ('pending_review','approved','rejected','import_failed')", name="ck_acquisition_items_review_status"),
        sa.CheckConstraint("consecutive_missing_runs >= 0", name="ck_acquisition_items_missing_runs"),
    )
    op.create_table(
        "acquisition_revisions",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("item_id", UUID, nullable=False),
        sa.Column("job_id", UUID, nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_bucket", sa.Text(), nullable=False),
        sa.Column("raw_path", sa.Text(), nullable=False),
        sa.Column("raw_sha256", sa.CHAR(64), nullable=False),
        sa.Column("raw_byte_size", sa.Integer(), nullable=False),
        sa.Column("raw_content_type", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("parsed_payload", JSON, nullable=False),
        sa.Column("ai_payload", JSON),
        sa.Column("material_diff", JSON, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["item_id"], ["acquisition_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["job_id"], ["acquisition_jobs.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("item_id", "raw_sha256", "parser_version", name="uq_acquisition_revisions_evidence"),
        sa.CheckConstraint("raw_sha256 ~ '^[0-9a-f]{64}$'", name="ck_acquisition_revisions_sha256"),
        sa.CheckConstraint("raw_byte_size >= 0", name="ck_acquisition_revisions_size"),
    )
    op.create_foreign_key("fk_acquisition_items_latest_revision", "acquisition_items", "acquisition_revisions", ["latest_revision_id"], ["id"], ondelete="RESTRICT", use_alter=True)
    op.create_table(
        "acquisition_media",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("revision_id", UUID, nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("bucket", sa.Text(), nullable=False),
        sa.Column("object_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="staged"),
        sa.Column("retention_state", sa.Text(), nullable=False, server_default="retain"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["revision_id"], ["acquisition_revisions.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("revision_id", "position", name="uq_acquisition_media_position"),
        sa.CheckConstraint("status IN ('staged','promoted','failed')", name="ck_acquisition_media_status"),
        sa.CheckConstraint("retention_state IN ('retain','orphaned','eligible_for_cleanup')", name="ck_acquisition_media_retention"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$' AND byte_size >= 0", name="ck_acquisition_media_integrity"),
    )
    op.create_table(
        "acquisition_contacts",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("revision_id", UUID, nullable=False, unique=True),
        sa.Column("contact_payload", JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["revision_id"], ["acquisition_revisions.id"], ondelete="RESTRICT"),
    )
    op.create_table(
        "acquisition_review_decisions",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("item_id", UUID, nullable=False),
        sa.Column("revision_id", UUID, nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reviewer_subject", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("promotion_result", JSON),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["item_id"], ["acquisition_items.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["revision_id"], ["acquisition_revisions.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("decision IN ('approved','rejected','import_failed')", name="ck_acquisition_review_decision"),
        sa.CheckConstraint("decision <> 'rejected' OR length(trim(reason)) > 0", name="ck_acquisition_review_rejection_reason"),
    )
    op.create_table(
        "listing_media",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("listing_id", UUID, nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("bucket", sa.Text(), nullable=False),
        sa.Column("object_path", sa.Text(), nullable=False),
        sa.Column("sha256", sa.CHAR(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["listing_id"], ["listings.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("listing_id", "position", name="uq_listing_media_listing_position"),
        sa.CheckConstraint("mime_type LIKE 'image/%' AND byte_size >= 0", name="ck_listing_media_valid"),
    )
    op.execute("""
        CREATE FUNCTION prevent_acquisition_history_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'acquisition history is immutable'; END; $$
    """)
    for table in ("acquisition_job_events", "acquisition_revisions", "acquisition_contacts", "acquisition_review_decisions"):
        op.execute(f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION prevent_acquisition_history_mutation()")
    for table in ("acquisition_sources", "acquisition_jobs", "acquisition_job_events", "acquisition_items", "acquisition_revisions", "acquisition_media", "acquisition_contacts", "acquisition_review_decisions", "listing_media"):
        op.execute(f"REVOKE ALL ON TABLE {table} FROM anon, authenticated")


def downgrade() -> None:
    connection = op.get_bind()
    count = connection.scalar(sa.text("SELECT count(*) FROM acquisition_revisions"))
    if count:
        raise RuntimeError("refusing to discard acquisition evidence history")
    op.drop_table("listing_media")
    for table in ("acquisition_review_decisions", "acquisition_contacts", "acquisition_media"):
        op.drop_table(table)
    op.drop_constraint("fk_acquisition_items_latest_revision", "acquisition_items", type_="foreignkey")
    for table in ("acquisition_revisions", "acquisition_items", "acquisition_job_events", "acquisition_jobs", "acquisition_sources"):
        op.drop_table(table)
    op.execute("DROP FUNCTION prevent_acquisition_history_mutation()")
