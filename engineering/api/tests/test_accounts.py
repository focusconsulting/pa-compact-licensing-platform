"""The Worker creates a new staff member in Cognito, removes a reset user's authenticator, and changes a PA's email, in the pool they sign in to."""

import uuid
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
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.user import User
from licensing_api.worker import dispatch_events
from tests.factories import make_user

# The ID the PA user pool gave the PA's account, which their user row keeps as its public_id.
_PA_ACCOUNT_ID = uuid.uuid4()


class RecordingIdentity(IdentityProvider):
    """Stands in for Cognito: records each call as (method, what it was called with) and reaches nothing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def invite_user(self, email: str) -> None:
        self.calls.append(('invite', email))

    async def remove_authenticator(self, email: str) -> None:
        self.calls.append(('remove_authenticator', email))

    async def change_email(self, current_email: str, new_email: str, account_id: str) -> None:
        self.calls.append(('change_email', f'{current_email} to {new_email} for {account_id}'))


@pytest.fixture
async def sessions_that_delete_test_users(
    committed_sessions,
) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Sessions that really commit, as the Worker needs. The users the test made are deleted when it ends."""
    yield committed_sessions
    async with committed_sessions() as session, session.begin():
        await session.execute(
            delete(EmailChangeRequest).where(
                col(EmailChangeRequest.previous_email).endswith('@accounts.example')
            )
        )
        await session.execute(delete(User).where(col(User.email).endswith('@accounts.example')))


async def _create_user_and_emit_event(
    sessions: async_sessionmaker[AsyncSession],
    event_type: EventType,
    *,
    is_active: bool,
    role: str = 'state_staff',
) -> str:
    async with sessions() as session, session.begin():
        user = await make_user(
            session,
            email=f'{event_type.value}.{role}.{is_active}@accounts.example',
            role=role,
            state_code='KS' if role == 'state_staff' else None,
            is_active=is_active,
        )
        await emit_event(session, await get_system_context(session), event_type, user)
        return user.email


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
    staff_identity, pa_identity = RecordingIdentity(), RecordingIdentity()
    registry = HandlerRegistry(account_handlers(staff_identity, pa_identity))
    email = await _create_user_and_emit_event(
        sessions_that_delete_test_users, event_type, is_active=True
    )

    # dispatch_events returns how many handler runs it attempted: one for the event, then none.
    assert await dispatch_events(sessions_that_delete_test_users, registry) == 1
    assert await dispatch_events(sessions_that_delete_test_users, registry) == 0

    assert (staff_identity.calls, pa_identity.calls) == ([(expected_call, email)], [])


async def test_the_worker_removes_a_reset_pas_authenticator_in_the_pa_pool(
    sessions_that_delete_test_users,
):
    staff_identity, pa_identity = RecordingIdentity(), RecordingIdentity()
    registry = HandlerRegistry(account_handlers(staff_identity, pa_identity))
    email = await _create_user_and_emit_event(
        sessions_that_delete_test_users, EventType.USER_MFA_RESET, is_active=True, role='licensee'
    )

    assert await dispatch_events(sessions_that_delete_test_users, registry) == 1

    assert (staff_identity.calls, pa_identity.calls) == ([], [('remove_authenticator', email)])


@pytest.mark.parametrize(
    'event_type', [EventType.USER_INVITED, EventType.USER_MFA_RESET], ids=lambda e: e.value
)
async def test_the_worker_makes_no_cognito_call_for_a_user_who_has_been_deactivated(
    sessions_that_delete_test_users, event_type
):
    staff_identity, pa_identity = RecordingIdentity(), RecordingIdentity()
    registry = HandlerRegistry(account_handlers(staff_identity, pa_identity))
    await _create_user_and_emit_event(sessions_that_delete_test_users, event_type, is_active=False)

    # The handler ran, and chose to do nothing.
    assert await dispatch_events(sessions_that_delete_test_users, registry) == 1

    assert (staff_identity.calls, pa_identity.calls) == ([], [])


async def test_the_worker_changes_a_pas_email_in_the_pa_pool_once_they_confirm_it(
    sessions_that_delete_test_users,
):
    staff_identity, pa_identity = RecordingIdentity(), RecordingIdentity()
    registry = HandlerRegistry(account_handlers(staff_identity, pa_identity))
    async with sessions_that_delete_test_users() as session, session.begin():
        user = await make_user(
            session, email='pat@accounts.example', role='licensee', public_id=_PA_ACCOUNT_ID
        )
        request = EmailChangeRequest(
            user_id=user.id,
            previous_email='pat@accounts.example',
            new_email='pat.new@accounts.example',
            created_by=user.created_by,
        )
        session.add(request)
        await emit_event(
            session,
            await get_system_context(session),
            EventType.PRACTITIONER_EMAIL_CHANGED,
            request,
        )

    assert await dispatch_events(sessions_that_delete_test_users, registry) == 1

    assert (staff_identity.calls, pa_identity.calls) == (
        [],
        [
            (
                'change_email',
                f'pat@accounts.example to pat.new@accounts.example for {_PA_ACCOUNT_ID}',
            )
        ],
    )
