"""Usage reporting for the current user's dashboard."""

from datetime import timedelta

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession
from app.core.time import start_of_utc_day
from app.models import Model, UsageLog
from app.schemas import DailyUsage, UsageItem, UsageSummary

router = APIRouter(prefix="/usage", tags=["Usage"])


@router.get("/summary", response_model=UsageSummary, summary="Today's usage summary")
async def usage_summary(user: CurrentUser, db: DbSession) -> UsageSummary:
    """Return today's request count, token totals, and remaining daily quota (UTC day)."""
    today = start_of_utc_day()
    row = (
        await db.execute(
            select(
                func.count(UsageLog.id),
                func.coalesce(func.sum(UsageLog.input_tokens), 0),
                func.coalesce(func.sum(UsageLog.output_tokens), 0),
                func.coalesce(func.sum(UsageLog.total_tokens), 0),
            ).where(UsageLog.user_id == user.id, UsageLog.created_at >= today)
        )
    ).one()
    limit = user.plan.daily_token_limit if user.plan else 0
    rpm = user.plan.requests_per_minute if user.plan else 0
    return UsageSummary(
        requests_today=row[0],
        input_tokens_today=row[1],
        output_tokens_today=row[2],
        total_tokens_today=row[3],
        tokens_remaining_today=max(0, limit - row[3]),
        requests_per_minute=rpm,
        daily_token_limit=limit,
    )


@router.get("/recent", response_model=list[UsageItem], summary="Recent requests")
async def recent_usage(user: CurrentUser, db: DbSession, limit: int = 50) -> list[UsageItem]:
    """List the most recent gateway requests with per-request token counts and latency.

    `limit` is clamped to 1–200 (default 50).
    """
    limit = min(max(limit, 1), 200)
    rows = (
        await db.execute(
            select(UsageLog, Model.name)
            .join(Model, UsageLog.model_id == Model.id)
            .where(UsageLog.user_id == user.id)
            .order_by(UsageLog.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        UsageItem(
            id=log.id,
            input_tokens=log.input_tokens,
            output_tokens=log.output_tokens,
            total_tokens=log.total_tokens,
            latency_ms=log.latency_ms,
            created_at=log.created_at,
            model_name=model_name,
        )
        for log, model_name in rows
    ]


@router.get("/daily", response_model=list[DailyUsage], summary="Daily usage history")
async def daily_usage(user: CurrentUser, db: DbSession, days: int = 14) -> list[DailyUsage]:
    """Return per-day request and token totals for charting.

    `days` is clamped to 1–90 (default 14). Days with no traffic are omitted.
    """
    days = min(max(days, 1), 90)
    since = start_of_utc_day() - timedelta(days=days - 1)
    date_expr = func.date(UsageLog.created_at)
    rows = (
        await db.execute(
            select(
                date_expr.label("date"),
                func.count(UsageLog.id).label("requests"),
                func.coalesce(func.sum(UsageLog.total_tokens), 0).label("tokens"),
            )
            .where(UsageLog.user_id == user.id, UsageLog.created_at >= since)
            .group_by(date_expr)
            .order_by(date_expr)
        )
    ).all()
    return [
        DailyUsage(date=str(row.date), requests=row.requests, tokens=row.tokens) for row in rows
    ]
