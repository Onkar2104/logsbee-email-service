"""Add the durable email queue, attempts, and worker health tables."""

import sqlalchemy as sa

from alembic import op

revision = "0002_email_queue"
down_revision = "0001_service_credentials"


def upgrade() -> None:
    op.create_table(
        "queued_emails",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("service_client_id", sa.UUID(), nullable=False),
        sa.Column("product", sa.String(length=100), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_digest", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("priority", sa.SmallInteger(), nullable=False),
        sa.Column("attempt_count", sa.SmallInteger(), nullable=False),
        sa.Column("payload", sa.LargeBinary(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_id", sa.Uuid(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(status = 'processing' AND lease_id IS NOT NULL AND lease_expires_at IS NOT NULL)"
            " OR (status <> 'processing' AND lease_id IS NULL AND lease_expires_at IS NULL)",
            name="ck_queued_emails_processing_lease",
        ),
        sa.CheckConstraint(
            "status IN ('queued','scheduled','processing','retrying','accepted','delivered',"
            "'failed','bounced','cancelled','expired','delivery_unknown')",
            name="ck_queued_emails_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_queued_emails_attempt_count"),
        sa.CheckConstraint("priority BETWEEN 0 AND 2", name="ck_queued_emails_priority"),
        sa.ForeignKeyConstraint(
            ["service_client_id"],
            ["service_clients.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "service_client_id", "product", "idempotency_key", name="uq_queued_emails_idempotency"
        ),
    )
    op.create_index(
        "ix_queued_emails_claim",
        "queued_emails",
        [sa.literal_column("priority DESC"), "available_at", "id"],
        unique=False,
        postgresql_where=sa.text("status IN ('queued','scheduled','retrying')"),
    )
    op.create_index(
        "ix_queued_emails_lease",
        "queued_emails",
        ["lease_expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'processing'"),
    )
    op.create_index(
        "ix_queued_emails_pending_expiration",
        "queued_emails",
        ["expires_at"],
        unique=False,
        postgresql_where=sa.text("status IN ('queued','scheduled','retrying')"),
    )
    op.create_index(
        "ix_queued_emails_product_history",
        "queued_emails",
        ["product", "created_at", "id"],
        unique=False,
    )
    op.create_table(
        "email_attempts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email_id", sa.Uuid(), nullable=False),
        sa.Column("attempt_number", sa.SmallInteger(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_message_id", sa.String(length=255), nullable=True),
        sa.Column("outcome", sa.String(length=24), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("attempt_number > 0", name="ck_email_attempts_number"),
        sa.ForeignKeyConstraint(["email_id"], ["queued_emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email_id", "attempt_number", name="uq_email_attempts_number"),
    )
    op.create_index(
        "ix_email_attempts_provider_message",
        "email_attempts",
        ["provider", "provider_message_id"],
        unique=False,
    )
    op.create_table(
        "worker_heartbeats",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("concurrency", sa.SmallInteger(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_worker_heartbeats_last_seen_at"),
        "worker_heartbeats",
        ["last_seen_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_worker_heartbeats_last_seen_at"), table_name="worker_heartbeats")
    op.drop_table("worker_heartbeats")
    op.drop_index("ix_email_attempts_provider_message", table_name="email_attempts")
    op.drop_table("email_attempts")
    op.drop_index("ix_queued_emails_product_history", table_name="queued_emails")
    op.drop_index(
        "ix_queued_emails_pending_expiration",
        table_name="queued_emails",
        postgresql_where=sa.text("status IN ('queued','scheduled','retrying')"),
    )
    op.drop_index(
        "ix_queued_emails_lease",
        table_name="queued_emails",
        postgresql_where=sa.text("status = 'processing'"),
    )
    op.drop_index(
        "ix_queued_emails_claim",
        table_name="queued_emails",
        postgresql_where=sa.text("status IN ('queued','scheduled','retrying')"),
    )
    op.drop_table("queued_emails")
