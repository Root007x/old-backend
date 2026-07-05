"""Admin-only payloads."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class UserAdminUpdate(BaseModel):
    is_active: bool | None = None
    role: str | None = Field(default=None, pattern="^(user|admin)$")
    plan_id: uuid.UUID | None = None


class AdminStats(BaseModel):
    users: int
    active_keys: int
    requests_today: int
    tokens_today: int
    errors_today: int


class RequestLogItem(BaseModel):
    request_id: str
    model: str
    status_code: int
    latency_ms: int
    error_message: str | None
    ip_address: str | None
    created_at: datetime
