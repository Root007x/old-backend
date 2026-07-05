"""Model catalog: aliases exposed by the gateway mapped to upstream endpoints."""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.time import utcnow
from app.db.base import Base

if TYPE_CHECKING:
    from app.models.usage import UsageLog


class Model(Base):
    __tablename__ = "models"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(160))
    endpoint_url: Mapped[str] = mapped_column(String(500))
    upstream_model: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(30), default="chat")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    max_context: Mapped[int] = mapped_column(Integer, default=8192)
    price_per_1k_tokens: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    usage_logs: Mapped[list["UsageLog"]] = relationship(back_populates="model")
