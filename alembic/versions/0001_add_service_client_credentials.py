"""Add service clients and rotatable public credentials.

Revision ID: 0001_service_credentials
Revises:
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_service_credentials"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create service authorization tables."""
    op.create_table(
        "service_clients",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("service_name", sa.String(length=100), nullable=False, unique=True),
        sa.Column("token_issuer", sa.String(length=255), nullable=False, unique=True),
        sa.Column("token_audience", sa.String(length=255), nullable=False),
        sa.Column("authorized_products", sa.JSON(), nullable=False),
        sa.Column("authorized_permissions", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "service_public_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "service_client_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("service_clients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key_id", sa.String(length=128), nullable=False, unique=True),
        sa.Column("public_key_pem", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_service_public_keys_service_client_id",
        "service_public_keys",
        ["service_client_id"],
    )


def downgrade() -> None:
    """Remove only the credential tables introduced by this revision."""
    op.drop_index("ix_service_public_keys_service_client_id", table_name="service_public_keys")
    op.drop_table("service_public_keys")
    op.drop_table("service_clients")

