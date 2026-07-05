"""Usage reporting payloads for the dashboard."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class UsageSummary(BaseModel):
    requests_today: int
    input_tokens_today: int
    output_tokens_today: int
    total_tokens_today: int
    tokens_remaining_today: int
    requests_per_minute: int
    daily_token_limit: int


class DailyUsage(BaseModel):
    date: str
    requests: int
    tokens: int


class UsageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency_ms: int
    created_at: datetime
    model_name: str
