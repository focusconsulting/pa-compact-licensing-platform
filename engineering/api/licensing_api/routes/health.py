import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Response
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
    description='Check the database is ready to accept requests. Answers 503 when it is not.',
    responses={503: {'model': ReadinessResponse, 'description': 'The database did not answer.'}},
)
async def ready(
    engine: Annotated[AsyncEngine, Depends(get_db_engine)],
    response: Response,
) -> ReadinessResponse:
    """Return whether the database answers a query, with status 503 when it does not.

    The load balancer sends requests only to a task whose check returns 200.
    """
    database_answered = await check_postgres(engine)
    if not database_answered:
        response.status_code = 503
    return ReadinessResponse(db=database_answered)
