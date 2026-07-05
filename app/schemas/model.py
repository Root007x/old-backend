"""Model catalog payloads (public listing and admin CRUD)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class ModelPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    display_name: str
    type: str
    status: str
    max_context: int


class AdminModelPublic(ModelPublic):
    endpoint_url: str
    upstream_model: str
    price_per_1k_tokens: float
    created_at: datetime
    updated_at: datetime


class ModelCreate(BaseModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,99}$")
    display_name: str = Field(min_length=2, max_length=160)
    endpoint_url: HttpUrl
    upstream_model: str = Field(min_length=1, max_length=300)
    type: str = Field(default="chat", pattern="^(chat|embedding|reranker)$")
    status: str = Field(default="active", pattern="^(active|inactive)$")
    max_context: int = Field(default=8192, ge=256, le=10_000_000)
    price_per_1k_tokens: float = Field(default=0, ge=0)


class ModelUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=160)
    endpoint_url: HttpUrl | None = None
    upstream_model: str | None = Field(default=None, min_length=1, max_length=300)
    status: str | None = Field(default=None, pattern="^(active|inactive)$")
    max_context: int | None = Field(default=None, ge=256, le=10_000_000)
    price_per_1k_tokens: float | None = Field(default=None, ge=0)
