"""HTTP middleware applied to every request: size guard, request IDs, access logs."""

import logging
import time
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings

settings = get_settings()
logger = logging.getLogger("spark-api")


async def request_guard(request: Request, call_next):
    request_id = request.headers.get("x-request-id", f"req_{uuid.uuid4().hex}")
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > settings.max_request_bytes:
                return JSONResponse(
                    status_code=413,
                    content={"detail": "Request body too large"},
                    headers={"X-Request-ID": request_id},
                )
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length"})
    started = time.perf_counter()
    response = await call_next(request)
    # Only set X-Request-ID if the route handler didn't already provide one
    # (e.g. gateway sets its own request_id tied to internal logs).
    if "x-request-id" not in response.headers:
        response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    logger.info(
        "request method=%s path=%s status=%s latency_ms=%s request_id=%s",
        request.method,
        request.url.path,
        response.status_code,
        int((time.perf_counter() - started) * 1000),
        request_id,
    )
    return response
