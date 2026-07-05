"""Forwarding of chat-completion requests to the upstream inference server.

Both the buffered and streaming paths share the same lifecycle: call the
upstream, extract reported token usage, reconcile the quota reservation,
and persist accounting records.
"""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models import ApiKey, Model, User
from app.services.rate_limit import RateLimiter
from app.services.usage import record_request

settings = get_settings()


@dataclass(slots=True)
class CompletionContext:
    """Everything needed to account for one gateway request after dispatch."""

    request_id: str
    user: User
    api_key: ApiKey
    model: Model
    limiter: RateLimiter
    quota_key: str
    reserved_tokens: int
    started: float
    ip_address: str | None

    @property
    def upstream_url(self) -> str:
        return f"{self.model.endpoint_url.rstrip('/')}/v1/chat/completions"

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self.started) * 1000)


def upstream_headers() -> dict[str, str]:
    headers = {"content-type": "application/json"}
    if settings.vllm_api_key:
        headers["authorization"] = f"Bearer {settings.vllm_api_key}"
    return headers


async def _finalize(
    db: AsyncSession,
    ctx: CompletionContext,
    *,
    status_code: int,
    usage: dict | None,
    error: str | None,
) -> None:
    """Settle the token reservation and persist request/usage logs."""
    actual_tokens = int((usage or {}).get("total_tokens") or 0)
    await ctx.limiter.reconcile_tokens(ctx.quota_key, ctx.reserved_tokens, actual_tokens)
    await record_request(
        db,
        request_id=ctx.request_id,
        user=ctx.user,
        api_key=ctx.api_key,
        model=ctx.model,
        status_code=status_code,
        latency_ms=ctx.elapsed_ms(),
        ip_address=ctx.ip_address,
        usage=usage,
        error=error,
    )


async def proxy_completion(
    db: AsyncSession, http: httpx.AsyncClient, payload: dict, ctx: CompletionContext
) -> JSONResponse:
    """Forward a non-streaming completion and relay the upstream response."""
    try:
        response = await http.post(ctx.upstream_url, json=payload, headers=upstream_headers())
    except httpx.HTTPError as exc:
        await _finalize(db, ctx, status_code=502, usage=None, error=str(exc))
        raise HTTPException(status_code=502, detail="Inference server unavailable") from exc

    try:
        body = response.json()
    except json.JSONDecodeError:
        body = {"error": {"message": "Inference server returned invalid JSON"}}
    usage = body.get("usage", {}) if isinstance(body, dict) else {}
    error = None if response.status_code < 400 else json.dumps(body)[:2000]
    await _finalize(db, ctx, status_code=response.status_code, usage=usage, error=error)
    return JSONResponse(
        content=body,
        status_code=response.status_code,
        headers={"X-Request-ID": ctx.request_id},
    )


async def stream_completion(
    db: AsyncSession, http: httpx.AsyncClient, payload: dict, ctx: CompletionContext
) -> AsyncIterator[bytes]:
    """Relay a streaming completion as SSE, sniffing the usage event on the way."""
    usage: dict = {}
    status_code = 200
    error: str | None = None
    try:
        async with http.stream(
            "POST", ctx.upstream_url, json=payload, headers=upstream_headers()
        ) as response:
            status_code = response.status_code
            if status_code >= 400:
                raw = await response.aread()
                error = raw.decode(errors="replace")[:2000]
                yield raw
                return
            async for line in response.aiter_lines():
                if not line:
                    yield b"\n"
                    continue
                if line.startswith("data: ") and line != "data: [DONE]":
                    try:
                        event = json.loads(line[6:])
                        if event.get("usage"):
                            usage = event["usage"]
                    except json.JSONDecodeError:
                        pass
                yield f"{line}\n".encode()
    except httpx.HTTPError as exc:
        status_code = 502
        error = str(exc)
        body = {"error": {"message": "Inference server unavailable", "type": "upstream_error"}}
        yield f"data: {json.dumps(body)}\n\ndata: [DONE]\n\n".encode()
    finally:
        # Shield _finalize from CancelledError (client disconnect) so that the
        # token reservation is always reconciled and usage is always persisted,
        # preventing quota leaks when the client drops the connection mid-stream.
        await asyncio.shield(_finalize(db, ctx, status_code=status_code, usage=usage, error=error))
