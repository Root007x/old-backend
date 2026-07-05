"""OpenAI-compatible gateway: validates, rate-limits, then hands off to services."""

import json
import time
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy import select

from app.api.deps import ApiPrincipal, DbSession, client_ip
from app.core.config import get_settings
from app.models import Model
from app.services.gateway import CompletionContext, proxy_completion, stream_completion
from app.services.rate_limit import RateLimiter, estimate_request_tokens

router = APIRouter(prefix="/v1", tags=["OpenAI compatible API"])
settings = get_settings()


async def read_body_capped(request: Request) -> bytes:
    """Read the body enforcing the size limit even for chunked requests,
    which carry no Content-Length for the middleware guard to check."""
    chunks: list[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > settings.max_request_bytes:
            raise HTTPException(status_code=413, detail="Request body too large")
        chunks.append(chunk)
    return b"".join(chunks)


async def parse_chat_payload(request: Request) -> dict:
    body = await read_body_capped(request)
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
    if not isinstance(payload, dict) or not payload.get("model"):
        raise HTTPException(status_code=422, detail="'model' is required")
    if not isinstance(payload.get("messages"), list) or not payload["messages"]:
        raise HTTPException(status_code=422, detail="'messages' must be a non-empty array")
    return payload


async def resolve_model(db: DbSession, alias: str) -> Model:
    model = await db.scalar(
        select(Model).where(Model.name == alias, Model.status == "active", Model.type == "chat")
    )
    if not model:
        raise HTTPException(status_code=404, detail=f"Model '{alias}' is not available")
    return model


@router.get("/models", summary="List models (OpenAI format)")
async def openai_models(principal: ApiPrincipal, db: DbSession) -> dict:
    """List active models in the OpenAI `GET /v1/models` response format.

    Authenticate with an API key: `Authorization: Bearer sk-...`.
    """
    del principal
    result = await db.scalars(
        select(Model).where(Model.status == "active").order_by(Model.name)
    )
    return {
        "object": "list",
        "data": [
            {
                "id": model.name,
                "object": "model",
                "created": int(model.created_at.timestamp()),
                "owned_by": "spark-api",
            }
            for model in result
        ],
    }


@router.post(
    "/chat/completions",
    summary="Create a chat completion",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["model", "messages"],
                        "properties": {
                            "model": {
                                "type": "string",
                                "description": "Model alias from `GET /v1/models`.",
                                "example": "bangla-chat",
                            },
                            "messages": {
                                "type": "array",
                                "description": "Chat history in OpenAI message format.",
                                "items": {
                                    "type": "object",
                                    "required": ["role", "content"],
                                    "properties": {
                                        "role": {
                                            "type": "string",
                                            "enum": ["system", "user", "assistant"],
                                        },
                                        "content": {"type": "string"},
                                    },
                                },
                                "example": [{"role": "user", "content": "Hello!"}],
                            },
                            "stream": {
                                "type": "boolean",
                                "description": "If true, respond with server-sent events.",
                                "default": False,
                            },
                            "max_tokens": {"type": "integer"},
                            "temperature": {"type": "number"},
                        },
                        "additionalProperties": True,
                    }
                }
            },
        }
    },
    responses={
        400: {"description": "Invalid JSON body"},
        403: {"description": "No active plan"},
        404: {"description": "Model is not available"},
        422: {"description": "'model' or 'messages' missing/invalid"},
        429: {"description": "Rate limit or daily token quota exceeded (see Retry-After)"},
    },
)
async def chat_completions(
    request: Request,
    principal: ApiPrincipal,
    db: DbSession,
):
    """OpenAI-compatible chat completions, proxied to the model's upstream server.

    Authenticate with an API key: `Authorization: Bearer sk-...`. All other OpenAI
    parameters are passed through to the upstream. With `stream: true` the response
    is a `text/event-stream` of OpenAI-format chunks ending in `data: [DONE]`, and
    usage is included in the final chunk. The `X-Request-ID` response header
    identifies the request in logs.
    """
    started = time.perf_counter()
    payload = await parse_chat_payload(request)
    user, api_key = principal
    model = await resolve_model(db, str(payload["model"]))
    plan = user.plan
    if not plan:
        raise HTTPException(status_code=403, detail="No active plan")

    redis: Redis = request.app.state.redis
    limiter = RateLimiter(redis)
    await limiter.check_request(user.id, plan.requests_per_minute)
    estimated = estimate_request_tokens(payload)
    quota_key, reserved = await limiter.reserve_tokens(user.id, estimated, plan.daily_token_limit)

    ctx = CompletionContext(
        request_id=f"req_{uuid.uuid4().hex}",
        user=user,
        api_key=api_key,
        model=model,
        limiter=limiter,
        quota_key=quota_key,
        reserved_tokens=reserved,
        started=started,
        ip_address=client_ip(request),
    )
    payload["model"] = model.upstream_model
    http = request.app.state.http
    if payload.get("stream"):
        existing = payload.get("stream_options")
        payload["stream_options"] = {**(existing if isinstance(existing, dict) else {}), "include_usage": True}
        return StreamingResponse(
            stream_completion(db, http, payload, ctx),
            media_type="text/event-stream",
            headers={"X-Request-ID": ctx.request_id, "Cache-Control": "no-cache"},
        )
    return await proxy_completion(db, http, payload, ctx)
