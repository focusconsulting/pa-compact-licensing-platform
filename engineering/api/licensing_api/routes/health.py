import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from licensing_api.dependencies import get_db_engine
from licensing_api.permissions import public
from licensing_api.responses import example

logger = logging.getLogger(__name__)

router = APIRouter(prefix='/health', tags=['health'], dependencies=[public()])


class LivenessResponse(BaseModel):
    """The liveness response: ``status`` is always ``ok``."""

    model_config = ConfigDict(json_schema_extra=example(status='ok'))

    status: str


class ReadinessResponse(BaseModel):
    """The readiness response: whether the database answered."""

    model_config = ConfigDict(json_schema_extra=example(db=True))

    db: bool


async def check_postgres(engine: AsyncEngine) -> bool:
    """Return whether the database answers a ``SELECT 1`` query. When it does not, log the error and return False."""
    try:
        async with engine.connect() as conn:
            await conn.execute(text('SELECT 1'))
        return True
    except Exception:
        logger.error('Postgres health check failed', exc_info=True)
        return False


@router.get(
    path='/live',
    name='Liveness check',
    description='Check that the API process is running. The readiness check says whether it can serve requests.',
)
async def live() -> LivenessResponse:
    """Return ``ok`` whenever the application is serving requests."""
    return LivenessResponse(status='ok')


@router.get(
    path='/ready',
    name='Ready check',
    description='Check the database and other services are ready to accept requests',
)
async def ready(
    engine: Annotated[AsyncEngine, Depends(get_db_engine)],
) -> ReadinessResponse:
    """Return whether the database answers a query."""
    return ReadinessResponse(db=await check_postgres(engine))
