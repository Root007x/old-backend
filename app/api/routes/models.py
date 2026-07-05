"""Public model catalog for authenticated dashboard users."""

from fastapi import APIRouter
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession
from app.models import Model
from app.schemas import ModelPublic

router = APIRouter(prefix="/models", tags=["Models"])


@router.get("", response_model=list[ModelPublic], summary="List available models")
async def list_models(user: CurrentUser, db: DbSession) -> list[Model]:
    """List active models with display names and context limits, for the dashboard.

    For the OpenAI-format equivalent used by SDKs, see `GET /v1/models`.
    """
    del user
    result = await db.scalars(
        select(Model).where(Model.status == "active").order_by(Model.display_name)
    )
    return list(result)
