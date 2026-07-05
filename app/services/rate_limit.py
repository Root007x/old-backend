"""Redis-backed request rate limiting and daily token quotas.

Token quotas use reserve-then-reconcile: an estimated amount is reserved
atomically before the upstream call, then adjusted to the actual usage
reported by the inference server afterwards.
"""

import math
import time
import uuid
from datetime import UTC, datetime

from fastapi import HTTPException, status
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

settings = get_settings()

QUOTA_KEY_TTL_SECONDS = 172_800  # keep daily counters for two days

RESERVE_SCRIPT = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local requested = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
if current + requested > limit then
  return -1
end
local updated = redis.call('INCRBY', KEYS[1], requested)
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
return updated
"""


class RateLimiter:
    def __init__(self, redis: Redis):
        self.redis = redis

    async def check_request(self, user_id: uuid.UUID, rpm: int) -> None:
        """Enforce the per-minute request limit using a fixed-window counter."""
        bucket = int(time.time() // 60)
        key = f"rate:user:{user_id}:minute:{bucket}"
        try:
            count = await self.redis.incr(key)
            if count == 1:
                await self.redis.expire(key, 70)
            if count > rpm:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded ({rpm} requests/minute)",
                    headers={"Retry-After": str(60 - int(time.time() % 60))},
                )
        except HTTPException:
            raise
        except RedisError as exc:
            if not settings.rate_limit_fail_open:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Rate limiter unavailable",
                ) from exc

    async def reserve_tokens(
        self, user_id: uuid.UUID, amount: int, daily_limit: int
    ) -> tuple[str, int]:
        """Atomically reserve tokens against today's quota; returns (key, reserved)."""
        today = datetime.now(UTC).strftime("%Y-%m-%d")
        key = f"tokens:user:{user_id}:daily:{today}"
        try:
            result = await self.redis.eval(
                RESERVE_SCRIPT,
                1,
                key,
                max(1, amount),
                daily_limit,
                QUOTA_KEY_TTL_SECONDS,
            )
            if int(result) < 0:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Daily token quota exceeded ({daily_limit} tokens/day)",
                )
            return key, max(1, amount)
        except HTTPException:
            raise
        except RedisError as exc:
            if settings.rate_limit_fail_open:
                return key, 0
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Quota service unavailable",
            ) from exc

    async def reconcile_tokens(self, key: str, reserved: int, actual: int) -> None:
        """Replace the reservation with the actual token usage (best effort)."""
        if reserved == 0:
            return
        difference = actual - reserved
        try:
            if difference:
                value = await self.redis.incrby(key, difference)
                if value < 0:
                    await self.redis.set(key, 0, ex=QUOTA_KEY_TTL_SECONDS)
        except RedisError:
            return


class AuthAttemptLimiter:
    """Brute-force protection for authentication endpoints.

    Two fixed-window counters: a coarse per-IP cap on all attempts, and a
    stricter per-identifier (email) cap counting only *failed* attempts,
    cleared on success so a legitimate login resets the budget.
    """

    IP_LIMIT = 20
    IP_WINDOW_SECONDS = 300
    IDENTIFIER_LIMIT = 5
    IDENTIFIER_WINDOW_SECONDS = 900

    def __init__(self, redis: Redis):
        self.redis = redis

    @staticmethod
    def _identifier_key(action: str, identifier: str) -> str:
        return f"auth-fail:{action}:{identifier.lower()}"

    async def _count(self, key: str, window: int) -> int:
        count = await self.redis.incr(key)
        if count == 1:
            await self.redis.expire(key, window)
        return count

    async def check(self, action: str, ip: str | None, identifier: str | None = None) -> None:
        """Raise 429 when the IP or the identifier has exhausted its attempt budget."""
        try:
            if ip:
                bucket = int(time.time() // self.IP_WINDOW_SECONDS)
                count = await self._count(
                    f"auth-ip:{action}:{ip}:{bucket}", self.IP_WINDOW_SECONDS
                )
                if count > self.IP_LIMIT:
                    raise _too_many_attempts(self.IP_WINDOW_SECONDS)
            if identifier:
                failures = await self.redis.get(self._identifier_key(action, identifier))
                if failures is not None and int(failures) >= self.IDENTIFIER_LIMIT:
                    raise _too_many_attempts(self.IDENTIFIER_WINDOW_SECONDS)
        except HTTPException:
            raise
        except RedisError as exc:
            if not settings.rate_limit_fail_open:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Authentication temporarily unavailable",
                ) from exc

    async def record_failure(self, action: str, identifier: str) -> None:
        try:
            await self._count(
                self._identifier_key(action, identifier), self.IDENTIFIER_WINDOW_SECONDS
            )
        except RedisError:
            pass

    async def reset(self, action: str, identifier: str) -> None:
        try:
            await self.redis.delete(self._identifier_key(action, identifier))
        except RedisError:
            pass


def _too_many_attempts(retry_after_seconds: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many attempts, please try again later",
        headers={"Retry-After": str(retry_after_seconds)},
    )


def estimate_request_tokens(payload: dict) -> int:
    """Rough pre-flight token estimate: ~4 chars per token plus the output budget."""
    characters = 0
    for message in payload.get("messages", []):
        content = message.get("content", "") if isinstance(message, dict) else ""
        if isinstance(content, str):
            characters += len(content)
        elif isinstance(content, list):
            characters += sum(
                len(item.get("text", ""))
                for item in content
                if isinstance(item, dict) and isinstance(item.get("text"), str)
            )
    input_estimate = max(1, math.ceil(characters / 4))
    output_budget = payload.get("max_completion_tokens") or payload.get("max_tokens") or 512
    try:
        output_budget = max(1, int(output_budget))
    except (TypeError, ValueError):
        output_budget = 512
    return input_estimate + output_budget
