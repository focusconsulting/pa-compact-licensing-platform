"""The Worker creates a new staff member in Cognito and removes a reset user's authenticator."""

from collections.abc import AsyncGenerator

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from licensing_api.accounts import account_handlers
from licensing_api.context import get_system_context
from licensing_api.events import HandlerRegistry
from licensing_api.identity import IdentityProvider
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.user import User
from licensing_api.worker import dispatch_events
from tests.factories import make_user


class RecordingIdentity(IdentityProvider):
    """Stands in for Cognito: records each call as (method, email) and reaches nothing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def invite_user(self, email: str) -> None:
        self.calls.append(('invite', email))

    async def remove_authenticator(self, email: str) -> None:
        self.calls.append(('remove_authenticator', email))


@pytest.fixture
async def sessions_that_delete_test_users(
    committed_sessions,
) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Sessions that really commit, as the Worker needs. The users the test made are deleted when it ends."""
    yield committed_sessions
    async with committed_sessions() as session, session.begin():
        await session.execute(delete(User).where(col(User.email).endswith('@accounts.example')))


async def _create_staff_user_and_emit_event(
    sessions: async_sessionmaker[AsyncSession], event_type: EventType, *, is_active: bool
) -> str:
    async with sessions() as session, session.begin():
        staff = await make_user(
            session,
            email=f'{event_type.value}.{is_active}@accounts.example',
            role='state_staff',
            state_code='KS',
            is_active=is_active,
        )
        await emit_event(session, await get_system_context(session), event_type, staff)
        return staff.email


@pytest.mark.parametrize(
    ('event_type', 'expected_call'),
    [
        pytest.param(EventType.USER_INVITED, 'invite', id='user_invited'),
        pytest.param(EventType.USER_MFA_RESET, 'remove_authenticator', id='user_mfa_reset'),
    ],
)
async def test_the_worker_makes_the_cognito_call_for_the_event_once_and_a_second_run_makes_none(
    sessions_that_delete_test_users, event_type, expected_call
):
    identity = RecordingIdentity()
    registry = HandlerRegistry(account_handlers(identity))
    email = await _create_staff_user_and_emit_event(
        sessions_that_delete_test_users, event_type, is_active=True
    )

    # dispatch_events returns how many handler runs it attempted: one for the event, then none.
    assert await dispatch_events(sessions_that_delete_test_users, registry) == 1
    assert await dispatch_events(sessions_that_delete_test_users, registry) == 0

    assert identity.calls == [(expected_call, email)]


@pytest.mark.parametrize(
    'event_type', [EventType.USER_INVITED, EventType.USER_MFA_RESET], ids=lambda e: e.value
)
async def test_the_worker_makes_no_cognito_call_for_a_user_who_has_been_deactivated(
    sessions_that_delete_test_users, event_type
):
    identity = RecordingIdentity()
    registry = HandlerRegistry(account_handlers(identity))
    await _create_staff_user_and_emit_event(
        sessions_that_delete_test_users, event_type, is_active=False
    )

    # The handler ran, and chose to do nothing.
    assert await dispatch_events(sessions_that_delete_test_users, registry) == 1

    assert identity.calls == []
