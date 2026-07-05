"""Registration, login, and session management for dashboard users."""

import jwt as pyjwt
from fastapi import APIRouter, HTTPException, Request, Response, status
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import (
    CurrentUser,
    DbSession,
    client_ip,
    current_token_claims,
    extract_session_token,
)
from app.core.config import get_settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.models import Plan, User
from app.schemas import AuthResponse, LoginRequest, PasswordChange, UserCreate, UserPublic
from app.services.rate_limit import AuthAttemptLimiter
from app.services.sessions import revoke_all_sessions, revoke_token

router = APIRouter(prefix="/auth", tags=["Authentication"])
settings = get_settings()


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        "session",
        token,
        max_age=settings.access_token_minutes * 60,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def attempt_limiter(request: Request) -> AuthAttemptLimiter:
    return AuthAttemptLimiter(request.app.state.redis)


@router.post(
    "/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new account",
    responses={
        409: {"description": "An account with this email already exists"},
        429: {"description": "Too many attempts from this address"},
    },
)
async def register(
    payload: UserCreate, request: Request, response: Response, db: DbSession
) -> AuthResponse:
    """Create a dashboard account on the free plan and log it in immediately.

    Sets the `session` cookie and returns the JWT with the created user profile.
    """
    await attempt_limiter(request).check("register", client_ip(request))
    email = str(payload.email).lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    plan = await db.scalar(select(Plan).where(Plan.name == "free", Plan.active.is_(True)))
    user = User(
        name=payload.name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        plan_id=plan.id if plan else None,
    )
    db.add(user)
    await db.commit()
    user = await db.scalar(
        select(User).options(selectinload(User.plan)).where(User.id == user.id)
    )
    token = create_access_token(user.id)
    set_session_cookie(response, token)
    return AuthResponse(access_token=token, user=UserPublic.model_validate(user))


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="Log in",
    responses={
        401: {"description": "Invalid email or password"},
        403: {"description": "Account disabled"},
        429: {"description": "Too many failed attempts for this account or address"},
    },
)
async def login(
    payload: LoginRequest, request: Request, response: Response, db: DbSession
) -> AuthResponse:
    """Authenticate with email and password.

    Sets the HTTP-only `session` cookie and returns the same JWT in the body for
    clients that prefer the `Authorization: Bearer` header. Repeated failures are
    rate-limited per account and per source address.
    """
    email = str(payload.email).lower()
    limiter = attempt_limiter(request)
    await limiter.check("login", client_ip(request), identifier=email)

    user = await db.scalar(
        select(User).options(selectinload(User.plan)).where(User.email == email)
    )
    if not user or not verify_password(payload.password, user.password_hash):
        await limiter.record_failure("login", email)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")

    await limiter.reset("login", email)
    token = create_access_token(user.id)
    set_session_cookie(response, token)
    return AuthResponse(access_token=token, user=UserPublic.model_validate(user))


from fastapi import Depends
from fastapi.security import OAuth2PasswordRequestForm
from typing import Annotated

@router.post(
    "/docs-login",
    include_in_schema=False,
    summary="Login for Swagger UI",
)
async def docs_login(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    response: Response,
    db: DbSession,
) -> dict:
    """OAuth2 compatible token login, used by Swagger UI Authorize button."""
    email = str(form_data.username).lower()
    limiter = attempt_limiter(request)
    await limiter.check("login", client_ip(request), identifier=email)

    user = await db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(form_data.password, user.password_hash):
        await limiter.record_failure("login", email)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account disabled")

    await limiter.reset("login", email)
    token = create_access_token(user.id)
    set_session_cookie(response, token)
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Log out")
async def logout(request: Request, response: Response) -> None:
    """Clear the `session` cookie and revoke the presented token server-side."""
    token = extract_session_token(
        request.headers.get("authorization"), request.cookies.get("session")
    )
    if token:
        redis: Redis = request.app.state.redis
        try:
            await revoke_token(redis, decode_access_token(token))
        except (pyjwt.InvalidTokenError, ValueError, KeyError):
            pass  # expired/garbage token: nothing to revoke
    response.delete_cookie("session", path="/")


@router.get("/me", response_model=UserPublic, summary="Get the current user")
async def me(user: CurrentUser) -> User:
    """Return the profile and plan of the authenticated user."""
    return user


@router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Change password",
    responses={
        400: {"description": "Current password is incorrect"},
        429: {"description": "Too many failed attempts"},
    },
)
async def change_password(
    payload: PasswordChange,
    request: Request,
    response: Response,
    user: CurrentUser,
    db: DbSession,
) -> None:
    """Change the authenticated user's password after verifying the current one.

    All other sessions are revoked; the current session is re-issued a fresh
    token via the `session` cookie.
    """
    limiter = attempt_limiter(request)
    await limiter.check("change-password", client_ip(request), identifier=user.email)
    if not verify_password(payload.current_password, user.password_hash):
        await limiter.record_failure("change-password", user.email)
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    await limiter.reset("change-password", user.email)

    user.password_hash = hash_password(payload.new_password)
    await db.commit()

    redis: Redis = request.app.state.redis
    await revoke_all_sessions(redis, user.id)
    await revoke_token(redis, current_token_claims(request))
    set_session_cookie(response, create_access_token(user.id))
