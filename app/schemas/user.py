"""Public representations of users and their plan."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr


class PlanPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    requests_per_minute: int
    daily_token_limit: int


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    email: EmailStr
    role: str
    is_active: bool
    plan: PlanPublic | None
    created_at: datetime
