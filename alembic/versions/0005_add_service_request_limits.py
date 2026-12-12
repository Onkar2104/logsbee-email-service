"""Add shared request counters and an index for email retention."""

import sqlalchemy as sa

from alembic import op

revision = "0005_service_request_limits"
down_revision = "0004_provider_events"


def upgrade() -> None:
    op.create_table(
        "service_request_limits",
        sa.Column(
            "service_client_id",
            sa.Uuid(),
            sa.ForeignKey("service_clients.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("minute", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("request_count", sa.Integer(), nullable=False),
    )
    op.create_index("ix_service_request_limits_minute", "service_request_limits", ["minute"])
    op.create_index("ix_queued_emails_updated_at", "queued_emails", ["updated_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_queued_emails_updated_at", table_name="queued_emails")
    op.drop_table("service_request_limits")
