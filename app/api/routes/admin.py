"""Admin-only endpoints: platform stats, user management, model catalog CRUD."""

import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.api.deps import AdminUser, DbSession
from app.core.time import start_of_utc_day
from app.models import ApiKey, Model, Plan, RequestLog, UsageLog, User
from app.schemas import (
    AdminModelPublic,
    AdminStats,
    ModelCreate,
    ModelUpdate,
    RequestLogItem,
    UserAdminUpdate,
    UserPublic,
)

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.get("/stats", response_model=AdminStats, summary="Platform stats")
async def stats(admin: AdminUser, db: DbSession) -> AdminStats:
    """Return platform-wide counters: users, active keys, today's requests/tokens/errors."""
    del admin
    today = start_of_utc_day()
    users = await db.scalar(select(func.count(User.id)))
    active_keys = await db.scalar(
        select(func.count(ApiKey.id)).where(ApiKey.status == "active")
    )
    usage = (
        await db.execute(
            select(
                func.count(UsageLog.id),
                func.coalesce(func.sum(UsageLog.total_tokens), 0),
            ).where(UsageLog.created_at >= today)
        )
    ).one()
    errors = await db.scalar(
        select(func.count(RequestLog.id)).where(
            RequestLog.created_at >= today, RequestLog.status_code >= 400
        )
    )
    return AdminStats(
        users=users or 0,
        active_keys=active_keys or 0,
        requests_today=usage[0],
        tokens_today=usage[1],
        errors_today=errors or 0,
    )


@router.get("/users", response_model=list[UserPublic], summary="List users")
async def users(
    admin: AdminUser, db: DbSession, limit: int = 100, offset: int = 0
) -> list[User]:
    """List registered users, newest first.

    Paginate with `limit` (clamped to 1–500, default 100) and `offset`.
    """
    del admin
    result = await db.scalars(
        select(User)
        .options(selectinload(User.plan))
        .order_by(User.created_at.desc())
        .limit(min(max(limit, 1), 500))
        .offset(max(offset, 0))
    )
    return list(result)


@router.patch(
    "/users/{user_id}",
    response_model=UserPublic,
    summary="Update a user",
    responses={
        400: {"description": "Cannot disable your own account, or plan not found"},
        404: {"description": "User not found"},
    },
)
async def update_user(
    user_id: uuid.UUID,
    payload: UserAdminUpdate,
    admin: AdminUser,
    db: DbSession,
) -> User:
    """Partially update a user: activate/deactivate, grant/revoke admin, or change plan.

    Admins cannot disable their own account.
    """
    user = await db.scalar(
        select(User).options(selectinload(User.plan)).where(User.id == user_id)
    )
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == admin.id and payload.is_active is False:
        raise HTTPException(status_code=400, detail="You cannot disable your own account")
    if payload.plan_id and not await db.scalar(select(Plan.id).where(Plan.id == payload.plan_id)):
        raise HTTPException(status_code=400, detail="Plan not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(user, field, value)
    await db.commit()
    return await db.scalar(
        select(User).options(selectinload(User.plan)).where(User.id == user.id)
    )


@router.get("/models", response_model=list[AdminModelPublic], summary="List all models")
async def admin_models(admin: AdminUser, db: DbSession) -> list[Model]:
    """List every model in the catalog, including inactive ones, with upstream endpoint details."""
    del admin
    result = await db.scalars(select(Model).order_by(Model.created_at.desc()))
    return list(result)


@router.post(
    "/models",
    response_model=AdminModelPublic,
    status_code=status.HTTP_201_CREATED,
    summary="Add a model",
    responses={409: {"description": "Model alias already exists"}},
)
async def create_model(payload: ModelCreate, admin: AdminUser, db: DbSession) -> Model:
    """Register a new model in the catalog.

    `name` is the public alias clients pass as `model` in `/v1/chat/completions`;
    `upstream_model` and `endpoint_url` identify the actual inference server.
    """
    del admin
    if await db.scalar(select(Model.id).where(Model.name == payload.name)):
        raise HTTPException(status_code=409, detail="Model alias already exists")
    model = Model(**payload.model_dump(mode="json"))
    model.endpoint_url = model.endpoint_url.rstrip("/")
    db.add(model)
    await db.commit()
    await db.refresh(model)
    return model


@router.patch(
    "/models/{model_id}",
    response_model=AdminModelPublic,
    summary="Update a model",
    responses={404: {"description": "Model not found"}},
)
async def update_model(
    model_id: uuid.UUID,
    payload: ModelUpdate,
    admin: AdminUser,
    db: DbSession,
) -> Model:
    """Partially update a model, e.g. set `status` to `active`/`disabled` or change its endpoint."""
    del admin
    model = await db.get(Model, model_id)
    if not model:
        raise HTTPException(status_code=404, detail="Model not found")
    for field, value in payload.model_dump(exclude_unset=True, mode="json").items():
        if field == "endpoint_url":
            value = value.rstrip("/")
        setattr(model, field, value)
    await db.commit()
    await db.refresh(model)
    return model


@router.get(
    "/request-logs",
    response_model=list[RequestLogItem],
    summary="Recent gateway request logs",
)
async def request_logs(
    admin: AdminUser, db: DbSession, limit: int = 100, offset: int = 0
) -> list[RequestLogItem]:
    """List recent gateway requests across all users, including failures, newest first.

    Paginate with `limit` (clamped to 1–500, default 100) and `offset`.
    """
    del admin
    result = await db.scalars(
        select(RequestLog)
        .order_by(RequestLog.created_at.desc())
        .limit(min(max(limit, 1), 500))
        .offset(max(offset, 0))
    )
    return [
        RequestLogItem(
            request_id=item.request_id,
            model=item.model,
            status_code=item.status_code,
            latency_ms=item.latency_ms,
            error_message=item.error_message,
            ip_address=item.ip_address,
            created_at=item.created_at,
        )
        for item in result
    ]
