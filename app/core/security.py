"""Password hashing, JWT session tokens, and API key generation/verification."""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

settings = get_settings()
password_hasher = PasswordHash.recommended()


class TokenClaims(NamedTuple):
    user_id: uuid.UUID
    jti: str
    issued_at: int
    expires_at: int


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return password_hasher.verify(password, password_hash)


def create_access_token(user_id: uuid.UUID) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "type": "access",
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> TokenClaims:
    payload = jwt.decode(
        token,
        settings.jwt_secret,
        algorithms=["HS256"],
        # "jti" is intentionally not required here so that tokens issued
        # before the jti field was introduced remain valid during rollout.
        # New tokens always include jti (see create_access_token).
        options={"require": ["sub", "iat", "exp"]},
    )
    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Wrong token type")
    return TokenClaims(
        user_id=uuid.UUID(payload["sub"]),
        jti=str(payload.get("jti") or ""),
        issued_at=int(payload["iat"]),
        expires_at=int(payload["exp"]),
    )


def api_key_digest(raw_key: str) -> str:
    return hmac.new(
        settings.api_key_pepper.encode(),
        raw_key.encode(),
        hashlib.sha256,
    ).hexdigest()


def generate_api_key(environment: str = "live") -> tuple[str, str, str]:
    """Return (raw key, lookup prefix, peppered digest); only the digest is stored."""
    env = "test" if environment == "test" else "live"
    raw_key = f"sk_{env}_{secrets.token_urlsafe(32)}"
    prefix = raw_key[:20]
    return raw_key, prefix, api_key_digest(raw_key)


def constant_time_key_match(raw_key: str, stored_digest: str) -> bool:
    return hmac.compare_digest(api_key_digest(raw_key), stored_digest)
