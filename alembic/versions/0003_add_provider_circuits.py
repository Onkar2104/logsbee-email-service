"""Separate provider attempts from leases and persist circuit state."""

import sqlalchemy as sa

from alembic import op

revision = "0003_provider_circuits"
down_revision = "0002_email_queue"


def upgrade() -> None:
    op.add_column("email_attempts", sa.Column("lease_id", sa.Uuid(), nullable=True))
    op.execute("UPDATE email_attempts SET lease_id = id")
    op.alter_column("email_attempts", "lease_id", nullable=False)
    op.create_index("ix_email_attempts_lease", "email_attempts", ["lease_id", "attempt_number"])
    op.create_index("ix_email_attempts_started", "email_attempts", ["started_at"])
    op.create_table(
        "provider_circuits",
        sa.Column("provider", sa.String(32), primary_key=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("opened_until", sa.DateTime(timezone=True)),
        sa.Column("probe_id", sa.Uuid()),
        sa.Column("probe_until", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("provider_circuits")
    op.drop_index("ix_email_attempts_started", table_name="email_attempts")
    op.drop_index("ix_email_attempts_lease", table_name="email_attempts")
    op.drop_column("email_attempts", "lease_id")
