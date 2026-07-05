"""HTTP layer: dependencies and route handlers."""

from fastapi import APIRouter

from app.api.routes import admin, auth, gateway, health, keys, models, usage

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(keys.router)
api_router.include_router(models.router)
api_router.include_router(usage.router)
api_router.include_router(admin.router)
api_router.include_router(gateway.router)
api_router.include_router(health.router)
