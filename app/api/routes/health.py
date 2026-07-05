"""Liveness/readiness probes and the Prometheus scrape endpoint."""

import hmac
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from app.core.config import get_settings
from app.db import SessionLocal

router = APIRouter()
logger = logging.getLogger("spark-api")
settings = get_settings()


@router.get("/health/live", tags=["Health"], summary="Liveness probe")
async def live() -> dict:
    """Return 200 if the process is running. Performs no dependency checks."""
    return {"status": "ok"}


@router.get(
    "/health/ready",
    tags=["Health"],
    summary="Readiness probe",
    responses={503: {"description": "Database or Redis is unreachable"}},
)
async def ready(request: Request) -> JSONResponse:
    """Check database and Redis connectivity; 200 when both pass, 503 otherwise."""
    checks = {"database": False, "redis": False}
    try:
        async with SessionLocal() as db:
            await db.execute(text("SELECT 1"))
            checks["database"] = True
    except Exception:
        logger.exception("Database readiness check failed")
    try:
        checks["redis"] = bool(await request.app.state.redis.ping())
    except Exception:
        logger.exception("Redis readiness check failed")
    healthy = all(checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "not_ready", "checks": checks},
    )


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    if settings.metrics_token:
        supplied = request.headers.get("authorization", "")
        expected = f"Bearer {settings.metrics_token}"
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(status_code=401, detail="Invalid metrics token")
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
