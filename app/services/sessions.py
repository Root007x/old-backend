"""Redis-backed revocation of JWT sessions.

Two mechanisms:
- a per-token denylist keyed by ``jti`` (used on logout), and
- a per-user "revoke everything issued before T" timestamp (used on
  password change), compared against the token's ``iat``.

Checks fail open on Redis errors: revocation is a hardening layer, and
sessions already re-verify ``is_active`` against the database on every
request.
"""

import logging
import time
import uuid

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.security import TokenClaims

settings = get_settings()
logger = logging.getLogger("spark-api")

_DENYLIST_KEY = "auth:revoked:{jti}"
_REVOKE_ALL_KEY = "auth:revoke-all:{user_id}"


async def revoke_token(redis: Redis, claims: TokenClaims) -> None:
    """Denylist a single token until it would have expired anyway."""
    ttl = max(1, claims.expires_at - int(time.time()))
    try:
        await redis.set(_DENYLIST_KEY.format(jti=claims.jti), "1", ex=ttl)
    except RedisError:
        logger.exception("Failed to denylist token jti=%s", claims.jti)


async def revoke_all_sessions(redis: Redis, user_id: uuid.UUID) -> None:
    """Invalidate every token issued to the user before this moment."""
    ttl = settings.access_token_minutes * 60
    try:
        await redis.set(_REVOKE_ALL_KEY.format(user_id=user_id), int(time.time()), ex=ttl)
    except RedisError:
        logger.exception("Failed to revoke sessions for user=%s", user_id)


async def is_token_revoked(redis: Redis, claims: TokenClaims) -> bool:
    try:
        if await redis.get(_DENYLIST_KEY.format(jti=claims.jti)):
            return True
        revoked_before = await redis.get(_REVOKE_ALL_KEY.format(user_id=claims.user_id))
        return revoked_before is not None and claims.issued_at < int(revoked_before)
    except RedisError:
        logger.exception("Revocation check failed; allowing token")
        return False
