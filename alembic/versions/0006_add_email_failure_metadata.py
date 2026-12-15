"""Store safe failure summaries and per-attempt diagnostics."""

import sqlalchemy as sa

from alembic import op

revision = "0006_email_failure_metadata"
down_revision = "0005_service_request_limits"


def upgrade() -> None:
    for table in ("queued_emails", "email_attempts"):
        op.add_column(table, sa.Column("failure_code", sa.String(40), nullable=True))
        op.add_column(table, sa.Column("failure_http_status", sa.SmallInteger(), nullable=True))
        op.add_column(table, sa.Column("failure_provider_code", sa.String(40), nullable=True))


def downgrade() -> None:
    for table in ("email_attempts", "queued_emails"):
        op.drop_column(table, "failure_provider_code")
        op.drop_column(table, "failure_http_status")
        op.drop_column(table, "failure_code")
