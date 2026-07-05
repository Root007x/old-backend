"""Application settings loaded from the environment (and optional .env file)."""

from functools import lru_cache

from pydantic import EmailStr, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "Spark API"
    environment: str = "development"
    database_url: str = "sqlite+aiosqlite:///./sparkapi.db"
    redis_url: str = "redis://localhost:6379/0"
    # Create tables directly from the ORM at startup (dev/tests). Deployments
    # should set this to false and run `alembic upgrade head` instead.
    auto_create_schema: bool = True
    # When set, GET /metrics requires `Authorization: Bearer <token>`.
    metrics_token: str = ""

    jwt_secret: str = "development-only-jwt-secret-change-me"
    api_key_pepper: str = "development-only-api-key-pepper-change-me"
    access_token_minutes: int = 60 * 24 * 7
    cookie_secure: bool = False
    allowed_origins: list[str] | str = ["http://localhost"]

    rate_limit_fail_open: bool = False
    max_request_bytes: int = 1_048_576
    upstream_timeout_seconds: float = 300
    vllm_api_key: str = ""

    admin_email: EmailStr = "admin@example.com"
    admin_password: str = "change-me-admin-password"
    admin_name: str = "Platform Admin"

    default_model_alias: str = "bangla-chat"
    default_model_display_name: str = "Bangla Chat"
    default_model_endpoint: str = "http://vllm:8000"
    default_upstream_model: str = ""
    default_model_max_context: int = 8192

    default_rpm: int = Field(default=60, ge=1)
    default_daily_tokens: int = Field(default=10_000, ge=1)

    @field_validator("allowed_origins", mode="before")
    @classmethod
    def parse_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def validate_production_secrets(settings: Settings) -> None:
    """Refuse to boot a production deployment that still uses default/weak secrets."""
    if not settings.is_production:
        return
    secrets = {
        "JWT_SECRET": settings.jwt_secret,
        "API_KEY_PEPPER": settings.api_key_pepper,
        "ADMIN_PASSWORD": settings.admin_password,
    }
    for name, value in secrets.items():
        if "change" in value.lower() or len(value) < 32:
            raise RuntimeError(f"{name} must be a strong secret in production")
