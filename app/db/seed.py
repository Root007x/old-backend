"""Idempotent seeding of the free plan, admin account, and default model."""

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models import Model, Plan, User

settings = get_settings()
logger = logging.getLogger("spark-api")


async def seed_defaults() -> None:
    async with SessionLocal() as db:
        plan = await db.scalar(select(Plan).where(Plan.name == "free"))
        if not plan:
            plan = Plan(
                name="free",
                requests_per_minute=settings.default_rpm,
                daily_token_limit=settings.default_daily_tokens,
            )
            db.add(plan)
            await db.flush()

        admin_email = str(settings.admin_email).lower()
        admin = await db.scalar(select(User).where(User.email == admin_email))
        if not admin:
            db.add(
                User(
                    name=settings.admin_name,
                    email=admin_email,
                    password_hash=hash_password(settings.admin_password),
                    role="admin",
                    plan_id=plan.id,
                )
            )

        model = await db.scalar(select(Model).where(Model.name == settings.default_model_alias))
        if not model:
            db.add(
                Model(
                    name=settings.default_model_alias,
                    display_name=settings.default_model_display_name,
                    endpoint_url=settings.default_model_endpoint.rstrip("/"),
                    upstream_model=settings.default_upstream_model,
                    max_context=settings.default_model_max_context,
                )
            )
        try:
            await db.commit()
        except IntegrityError:
            # Another replica seeded the same rows concurrently; that's fine.
            await db.rollback()
            logger.info("Seed rows already created by a concurrent instance")
