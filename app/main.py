"""Application entry point: builds the FastAPI app and manages its lifecycle."""

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.api import api_router
from app.core.config import get_settings, validate_production_secrets
from app.core.logging import configure_logging
from app.core.middleware import request_guard
from app.db import create_schema
from app.db.seed import seed_defaults

settings = get_settings()
configure_logging()

API_DESCRIPTION = """
Inference gateway with an OpenAI-compatible API plus a dashboard backend.

## Authentication

There are two independent auth mechanisms:

- **Dashboard endpoints** (`/auth`, `/keys`, `/models`, `/usage`, `/admin`) use a JWT
  issued by `POST /auth/login`, sent either as an `Authorization: Bearer <token>`
  header or via the `session` cookie set on login.
- **Gateway endpoints** (`/v1/*`) use an API key created via `POST /keys`, sent as
  `Authorization: Bearer sk-...`. These are the endpoints OpenAI SDKs talk to.

## Rate limiting

Gateway requests are limited per user by plan: requests per minute and a daily
token quota. Exceeding either returns `429` with a `Retry-After` header.
"""

TAGS_METADATA = [
    {
        "name": "Authentication",
        "description": "Register, log in, and manage the dashboard session. "
        "Login sets an HTTP-only `session` cookie and also returns the JWT.",
    },
    {
        "name": "API keys",
        "description": "Create, list, and revoke API keys used to call the `/v1` gateway. "
        "The full key is shown **only once**, at creation time.",
    },
    {
        "name": "Models",
        "description": "Catalog of models available to the current user.",
    },
    {
        "name": "Usage",
        "description": "Token and request consumption for the current user.",
    },
    {
        "name": "Admin",
        "description": "Platform administration: stats, user management, and model catalog CRUD. "
        "Requires an admin account.",
    },
    {
        "name": "OpenAI compatible API",
        "description": "Drop-in OpenAI-compatible endpoints. Point any OpenAI SDK at this "
        "server's base URL `/v1` with an API key from `/keys`. Supports streaming "
        "(`stream: true`) with usage reporting.",
    },
    {
        "name": "Health",
        "description": "Liveness and readiness probes for orchestrators and load balancers.",
    },
]




@asynccontextmanager
async def lifespan(app: FastAPI):
    validate_production_secrets(settings)
    if settings.auto_create_schema:
        # Dev/test convenience only; deployments apply Alembic migrations instead.
        await create_schema()
    await seed_defaults()
    app.state.redis = Redis.from_url(settings.redis_url, decode_responses=True)
    app.state.http = httpx.AsyncClient(
        timeout=settings.upstream_timeout_seconds,
        limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
    )
    try:
        yield
    finally:
        await app.state.http.aclose()
        await app.state.redis.aclose()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description=API_DESCRIPTION,
        openapi_tags=TAGS_METADATA,
        docs_url="/docs" if not settings.is_production else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    # Register security schemes so Swagger UI shows the Authorize button.
    app.openapi_schema = None  # reset cached schema

    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        from fastapi.openapi.utils import get_openapi
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            tags=app.openapi_tags,
        )
        schema.setdefault("components", {})
        schema["components"]["securitySchemes"] = {
            "JWT": {
                "type": "oauth2",
                "flows": {
                    "password": {
                        "tokenUrl": "/auth/docs-login",
                        "scopes": {}
                    }
                },
                "description": "Log in with your dashboard email and password to use protected dashboard endpoints.",
            },
            "APIKey": {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "API Key",
                "description": "Used for gateway `/v1/*` endpoints. Paste your `sk_live_...` key from `POST /keys`.",
            },
        }
        # Apply security globally so padlocks show up on endpoints in Swagger UI
        schema["security"] = [{"JWT": []}, {"APIKey": []}]
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.middleware("http")(request_guard)
    app.include_router(api_router)
    return app


app = create_app()
