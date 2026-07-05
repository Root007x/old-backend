import os

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["REDIS_URL"] = "redis://localhost:6379/15"
os.environ["JWT_SECRET"] = "test-jwt-secret-that-is-definitely-long-enough"
os.environ["API_KEY_PEPPER"] = "test-key-pepper-that-is-definitely-long-enough"
os.environ["ADMIN_PASSWORD"] = "test-admin-password"


class FakeRedis:
    """Minimal in-memory stand-in for the redis.asyncio client used in tests."""

    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    async def incr(self, key: str) -> int:
        value = int(self.values.get(key, 0)) + 1
        self.values[key] = value
        return value

    async def incrby(self, key: str, value: int) -> int:
        updated = int(self.values.get(key, 0)) + value
        self.values[key] = updated
        return updated

    async def expire(self, key: str, seconds: int) -> bool:
        return key in self.values and seconds > 0

    async def get(self, key: str) -> object | None:
        return self.values.get(key)

    async def set(self, key: str, value: object, **kwargs: object) -> bool:
        del kwargs
        self.values[key] = value
        return True

    async def delete(self, key: str) -> int:
        return 0 if self.values.pop(key, None) is None else 1

    async def eval(self, script: str, key_count: int, key: str, *args: object) -> int:
        del script, key_count
        requested, limit, _ttl = (int(value) for value in args)
        current = int(self.values.get(key, 0))
        if current + requested > limit:
            return -1
        self.values[key] = current + requested
        return int(self.values[key])

    async def ping(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None
