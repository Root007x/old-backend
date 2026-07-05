"""Persistence of per-request accounting records and Prometheus counters."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.metrics import API_LATENCY, API_REQUESTS, API_TOKENS
from app.core.time import utcnow
from app.models import ApiKey, Model, RequestLog, UsageLog, User


async def record_request(
    db: AsyncSession,
    *,
    request_id: str,
    user: User,
    api_key: ApiKey,
    model: Model,
    status_code: int,
    latency_ms: int,
    ip_address: str | None,
    usage: dict | None = None,
    error: str | None = None,
) -> None:
    """Write a RequestLog always, plus a UsageLog and metrics on success."""
    usage = usage or {}
    input_tokens = int(usage.get("prompt_tokens") or 0)
    output_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or input_tokens + output_tokens)
    db.add(
        RequestLog(
            request_id=request_id,
            user_id=user.id,
            api_key_id=api_key.id,
            model=model.name,
            status_code=status_code,
            latency_ms=latency_ms,
            error_message=(error or "")[:2000] or None,
            ip_address=ip_address,
        )
    )
    if status_code < 400:
        db.add(
            UsageLog(
                user_id=user.id,
                api_key_id=api_key.id,
                model_id=model.id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                total_tokens=total_tokens,
                latency_ms=latency_ms,
            )
        )
        api_key.last_used_at = utcnow()
        API_TOKENS.labels(model=model.name, direction="input").inc(input_tokens)
        API_TOKENS.labels(model=model.name, direction="output").inc(output_tokens)
    await db.commit()
    API_REQUESTS.labels(model=model.name, status=str(status_code)).inc()
    API_LATENCY.labels(model=model.name).observe(latency_ms / 1000)
