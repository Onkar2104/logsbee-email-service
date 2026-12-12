"""Calling backend registration and authorization settings."""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base

if TYPE_CHECKING:
    from app.models.service_public_key import ServicePublicKey


class ServiceClient(Base):
    """An authorized LogsBee backend that can submit email requests."""

    __tablename__ = "service_clients"

    id: Mapped[UUID] = mapped_column(PostgreSQLUUID(as_uuid=True), primary_key=True, default=uuid4)
    service_name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    token_issuer: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    token_audience: Mapped[str] = mapped_column(String(255), nullable=False)
    authorized_products: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    authorized_permissions: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    public_keys: Mapped[list["ServicePublicKey"]] = relationship(
        back_populates="service_client", cascade="all, delete-orphan"
    )


class ServiceRequestLimit(Base):
    __tablename__ = "service_request_limits"

    service_client_id: Mapped[UUID] = mapped_column(
        ForeignKey("service_clients.id", ondelete="CASCADE"), primary_key=True
    )
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, index=True)
    request_count: Mapped[int] = mapped_column(Integer)
