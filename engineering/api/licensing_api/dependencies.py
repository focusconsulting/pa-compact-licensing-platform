from collections.abc import AsyncGenerator

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from licensing_api.identity import IdentityProvider
from licensing_api.payments import PaymentProvider
from licensing_api.storage import Storage


def get_db_engine(request: Request) -> AsyncEngine:
    """Return the database engine the app created at start-up. A FastAPI dependency."""
    return request.app.state.db_engine


async def get_db_session(request: Request) -> AsyncGenerator[AsyncSession]:
    """Open a database session for one request and close it when the request ends. A FastAPI dependency."""
    async with request.app.state.session_factory() as session:
        yield session


def get_pa_identity(request: Request) -> IdentityProvider:
    """Return the client for the PA user pool, which the app created at start-up. A FastAPI dependency."""
    return request.app.state.pa_identity


def get_storage(request: Request) -> Storage:
    """Return the client for the documents bucket, which the app created at start-up. A FastAPI dependency."""
    return request.app.state.storage


def get_payment_provider(request: Request) -> PaymentProvider:
    """Return the payment provider's client, which the app created at start-up. A FastAPI dependency."""
    return request.app.state.payment_provider
