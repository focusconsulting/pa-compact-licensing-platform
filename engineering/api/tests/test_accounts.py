"""The Worker creates a new staff member in Cognito and removes a reset user's authenticator."""

from collections.abc import AsyncGenerator

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlmodel import col

from licensing_api.accounts import account_handlers
from licensing_api.context import system_context
from licensing_api.events import HandlerRegistry
from licensing_api.identity import IdentityProvider
from licensing_api.repo.domain_event import EventType, emit
from licensing_api.repo.user import User
from licensing_api.worker import dispatch_events
from tests.factories import make_user


class RecordingIdentity(IdentityProvider):
    """Records each call instead of reaching Cognito."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def invite(self, email: str) -> None:
        self.calls.append(('invite', email))

    async def remove_authenticator(self, email: str) -> None:
        self.calls.append(('remove_authenticator', email))


_CASES = [
    (EventType.USER_INVITED, 'invite'),
    (EventType.USER_MFA_RESET, 'remove_authenticator'),
]


@pytest.fixture
async def sessions(committed_sessions) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Committed sessions, as the dispatcher needs, that delete the users the test made."""
    yield committed_sessions
    async with committed_sessions() as session, session.begin():
        await session.execute(delete(User).where(col(User.email).endswith('@accounts.example')))


async def _emit_for_new_user(
    sessions: async_sessionmaker[AsyncSession], event_type: EventType, *, is_active: bool = True
) -> str:
    async with sessions() as session, session.begin():
        staff = await make_user(
            session,
            email=f'{event_type.value}.{is_active}@accounts.example',
            role='state_staff',
            state_code='KS',
            is_active=is_active,
        )
        await emit(session, await system_context(session), event_type, staff)
        return staff.email


@pytest.mark.parametrize(('event_type', 'call'), _CASES)
async def test_the_worker_acts_once_for_the_user_even_when_the_event_is_replayed(
    sessions, event_type, call
):
    identity = RecordingIdentity()
    registry = HandlerRegistry(account_handlers(identity))
    email = await _emit_for_new_user(sessions, event_type)

    assert await dispatch_events(sessions, registry) == 1
    assert await dispatch_events(sessions, registry) == 0

    assert identity.calls == [(call, email)]


@pytest.mark.parametrize(('event_type', 'call'), _CASES)
async def test_nothing_is_done_for_a_user_deactivated_before_the_worker_ran(
    sessions, event_type, call
):
    identity = RecordingIdentity()
    await _emit_for_new_user(sessions, event_type, is_active=False)

    assert await dispatch_events(sessions, HandlerRegistry(account_handlers(identity))) == 1

    assert identity.calls == []
