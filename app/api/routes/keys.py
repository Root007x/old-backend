"""Self-service API key management."""

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.core.security import generate_api_key
from app.core.time import utcnow
from app.models import ApiKey
from app.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyPublic

router = APIRouter(prefix="/keys", tags=["API keys"])

MAX_ACTIVE_KEYS = 10


@router.get("", response_model=list[ApiKeyPublic], summary="List API keys")
async def list_keys(user: CurrentUser, db: DbSession) -> list[ApiKey]:
    """List all of the current user's API keys, newest first.

    Only the key prefix is returned — the full secret is available exclusively
    in the response of the create call.
    """
    result = await db.scalars(
        select(ApiKey).where(ApiKey.user_id == user.id).order_by(ApiKey.created_at.desc())
    )
    return list(result)


@router.post(
    "",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    summary="Create an API key",
    responses={409: {"description": f"Maximum {MAX_ACTIVE_KEYS} active keys per account"}},
)
async def create_key(payload: ApiKeyCreate, user: CurrentUser, db: DbSession) -> ApiKeyCreated:
    """Create a new API key for calling the `/v1` gateway.

    The response includes the full secret in the `key` field — **store it now**;
    it cannot be retrieved again later.
    """
    active_keys = await db.scalars(
        select(ApiKey.id).where(ApiKey.user_id == user.id, ApiKey.status == "active")
    )
    if len(list(active_keys)) >= MAX_ACTIVE_KEYS:
        raise HTTPException(
            status_code=409, detail=f"Maximum {MAX_ACTIVE_KEYS} active keys per account"
        )

    raw, prefix, digest = generate_api_key(payload.environment)
    key = ApiKey(
        user_id=user.id,
        name=payload.name.strip(),
        key_prefix=prefix,
        key_hash=digest,
        environment=payload.environment,
    )
    db.add(key)
    await db.commit()
    await db.refresh(key)
    public = ApiKeyPublic.model_validate(key)
    return ApiKeyCreated(**public.model_dump(), key=raw)


@router.delete(
    "/{key_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke an API key",
    responses={404: {"description": "API key not found"}},
)
async def revoke_key(key_id: uuid.UUID, user: CurrentUser, db: DbSession) -> None:
    """Permanently revoke one of the current user's API keys."""
    key = await db.scalar(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == user.id)
    )
    if not key:
        raise HTTPException(status_code=404, detail="API key not found")
    key.status = "revoked"
    key.revoked_at = utcnow()
    await db.commit()
