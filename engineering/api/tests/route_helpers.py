"""Helpers shared by the tests that call routes through the test client.

The ``route_db_session`` fixture's session lives on the app's event loop, so each helper here
that reads or writes the database runs its query there.
"""

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, col, select

from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.state import State
from licensing_api.repo.user import User
from tests.event_helpers import fetch_event_types_about_records
from tests.factories import make_pa_with_sign_in_email, make_user


def run_on_app_event_loop[T](
    client: TestClient, coroutine_function: Callable[[], Awaitable[T]]
) -> T:
    """Run ``coroutine_function`` on the app's event loop, where ``route_db_session`` lives, and return its result."""
    portal = client.portal
    assert portal is not None, 'the test client is not started'
    return portal.call(coroutine_function)


def format_time_as_json(instant: datetime) -> str:
    """Return ``instant``, a UTC time, as the API writes it in JSON: ISO 8601 ending in ``Z``."""
    return instant.isoformat().replace('+00:00', 'Z')


def refresh_from_database[T](client: TestClient, session: AsyncSession, record: T) -> T:
    """Read ``record`` again from the database, because a route changed its row, and return it."""
    run_on_app_event_loop(client, lambda: session.refresh(record))
    return record


def set_state_columns(
    client: TestClient, session: AsyncSession, state_codes: list[str], **column_values: object
) -> None:
    """Set ``column_values`` on the row of each state in ``state_codes``."""

    async def _update_state_columns() -> None:
        await session.execute(
            update(State).where(col(State.code).in_(state_codes)).values(**column_values)
        )

    run_on_app_event_loop(client, _update_state_columns)


def make_state_staff_with_grants(
    client: TestClient,
    session: AsyncSession,
    state_code: str,
    grants: list[str],
    **user_fields: Any,
) -> User:
    """Insert a state staff user holding ``grants`` in ``state_code``, and return the user.

    ``user_fields`` replace the user's other columns, such as ``given_name``.
    """
    return run_on_app_event_loop(
        client,
        lambda: make_user(
            session,
            role='state_staff',
            state_code=state_code,
            permissions={state_code: grants},
            **user_fields,
        ),
    )


def make_pa_with_sign_in_email_on_app_event_loop(
    client: TestClient, session: AsyncSession, **practitioner_overrides: Any
) -> tuple[str, Practitioner]:
    """Insert a PA named Pat Assistant, born 1990-01-01, and return the email they sign in with and their practitioner record.

    ``practitioner_overrides`` replace columns of the practitioner record.
    """
    return run_on_app_event_loop(
        client, lambda: make_pa_with_sign_in_email(session, **practitioner_overrides)
    )


def fetch_privilege_requests_of_practitioner(
    client: TestClient, session: AsyncSession, practitioner: Practitioner
) -> list[PrivilegeRequest]:
    """Return the practitioner's privilege requests as the database holds them now, by state code and then oldest first."""

    async def _fetch_privilege_requests() -> list[PrivilegeRequest]:
        statement = (
            select(PrivilegeRequest)
            .where(col(PrivilegeRequest.practitioner_id) == practitioner.id)
            .order_by(col(PrivilegeRequest.remote_state_code), col(PrivilegeRequest.id))
            .execution_options(populate_existing=True)
        )
        return list((await session.scalars(statement)).all())

    return run_on_app_event_loop(client, _fetch_privilege_requests)


def fetch_event_types_about_records_on_app_event_loop(
    client: TestClient, session: AsyncSession, *records: SQLModel
) -> list[str]:
    """Return the type of every event recorded about any of ``records``, oldest first."""
    return run_on_app_event_loop(client, lambda: fetch_event_types_about_records(session, *records))
