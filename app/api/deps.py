"""FastAPI dependencies for database sessions and authentication.

Two auth schemes coexist:
- JWT sessions (cookie or bearer) for dashboard users -> CurrentUser / AdminUser
- API keys (``sk_live_...`` / ``sk_test_...``) for gateway calls -> ApiPrincipal
"""

from typing import Annotated

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import TokenClaims, constant_time_key_match, decode_access_token
from app.db import get_db
from app.models import ApiKey, User
from app.services.sessions import is_token_revoked

DbSession = Annotated[AsyncSession, Depends(get_db)]


def extract_session_token(
    authorization: str | None = None, session: str | None = None
) -> str | None:
    """Prefer the Authorization bearer header, fall back to the session cookie."""
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return session


async def get_current_user(
    request: Request,
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
    session: Annotated[str | None, Cookie()] = None,
) -> User:
    token = extract_session_token(authorization, session)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    try:
        claims = decode_access_token(token)
    except (jwt.InvalidTokenError, ValueError, KeyError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session"
        ) from exc

    if await is_token_revoked(request.app.state.redis, claims):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has been revoked"
        )

    user = await db.scalar(
        select(User).options(selectinload(User.plan)).where(User.id == claims.user_id)
    )
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account disabled")
    request.state.token_claims = claims
    return user


def current_token_claims(request: Request) -> TokenClaims:
    """Claims of the token that authenticated this request (set by get_current_user)."""
    return request.state.token_claims


async def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin only")
    return user


async def get_api_key_principal(
    request: Request,
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> tuple[User, ApiKey]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing API key")

    raw_key = authorization[7:].strip()
    if not raw_key.startswith(("sk_live_", "sk_test_")) or len(raw_key) < 30:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    prefix = raw_key[:20]
    api_key = await db.scalar(
        select(ApiKey)
        .options(selectinload(ApiKey.user).selectinload(User.plan))
        .where(ApiKey.key_prefix == prefix)
    )
    if (
        not api_key
        or api_key.status != "active"
        or not api_key.user.is_active
        or not constant_time_key_match(raw_key, api_key.key_hash)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    request.state.user = api_key.user
    request.state.api_key = api_key
    return api_key.user, api_key


def client_ip(request: Request) -> str | None:
    """The connecting client's IP.

    ``X-Forwarded-For`` is deliberately not parsed here: uvicorn's
    ``--proxy-headers`` already rewrites ``request.client`` from it, but only
    for connections from proxies listed in ``FORWARDED_ALLOW_IPS`` — so the
    value is spoof-proof when that variable is configured correctly.
    """
    return request.client.host if request.client else None


CurrentUser = Annotated[User, Depends(get_current_user)]
AdminUser = Annotated[User, Depends(require_admin)]
ApiPrincipal = Annotated[tuple[User, ApiKey], Depends(get_api_key_principal)]
