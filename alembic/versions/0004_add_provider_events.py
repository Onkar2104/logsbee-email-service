"""Persist deduplicated provider events and product-scoped suppressions."""

import sqlalchemy as sa

from alembic import op

revision = "0004_provider_events"
down_revision = "0003_provider_circuits"


def upgrade() -> None:
    op.create_table(
        "provider_events",
        sa.Column("fingerprint", sa.LargeBinary(), primary_key=True),
        sa.Column(
            "attempt_id",
            sa.Uuid(),
            sa.ForeignKey("email_attempts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(32), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_provider_events_attempt_id", "provider_events", ["attempt_id"])
    op.create_index("ix_provider_events_received_at", "provider_events", ["received_at"])
    op.create_table(
        "suppressed_recipients",
        sa.Column("product", sa.String(100), primary_key=True),
        sa.Column("recipient_digest", sa.LargeBinary(), primary_key=True),
        sa.Column("reason", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("suppressed_recipients")
    op.drop_table("provider_events")
