"""Creating a system operator from the command line, as a new environment's first account."""

import logging

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api import operators
from licensing_api.operators import OperatorExistsError, create_operator
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.domain_event import DomainEvent
from licensing_api.repo.user import SYSTEM_USER_EMAIL, User
from tests.factories import get_system_user_id, make_user

_OPERATOR_EMAIL = 'pat.morgan@example.org'


async def _fetch_operator_records(
    session: AsyncSession, email: str
) -> tuple[tuple, list[tuple], list[str]]:
    """The user with ``email`` as (email, names, role, state, active, permissions, created_by), their audit entries, and their event types."""
    user = (await session.scalars(select(User).where(col(User.email) == email))).one()
    audit = (
        await session.scalars(
            select(AuditLogEntry).where(
                col(AuditLogEntry.entity_type) == 'users', col(AuditLogEntry.entity_id) == user.id
            )
        )
    ).all()
    events = (
        await session.scalars(
            select(col(DomainEvent.type)).where(
                col(DomainEvent.aggregate_type) == 'users', col(DomainEvent.aggregate_id) == user.id
            )
        )
    ).all()
    row = (
        user.email,
        user.given_name,
        user.family_name,
        user.role,
        user.state_code,
        user.is_active,
        user.permissions,
        user.created_by,
    )
    return row, [(entry.action, entry.actor_user_id, entry.after) for entry in audit], list(events)


async def test_creating_an_operator_adds_an_active_admin_with_an_audit_entry_and_an_invitation_event(
    db_session, rolled_back_sessions
):
    system_user_id = await get_system_user_id(db_session)

    await create_operator(
        rolled_back_sessions, email=_OPERATOR_EMAIL, given_name='Pat', family_name='Morgan'
    )

    assert await _fetch_operator_records(db_session, _OPERATOR_EMAIL) == (
        (_OPERATOR_EMAIL, 'Pat', 'Morgan', 'admin', None, True, {}, system_user_id),
        [
            (
                'user.created',
                system_user_id,
                {'role': 'admin', 'state_code': None, 'permissions': {}},
            )
        ],
        ['user.invited'],
    )


async def test_creating_an_operator_whose_email_has_an_account_raises_and_adds_nothing(
    db_session, rolled_back_sessions
):
    await make_user(db_session, email=_OPERATOR_EMAIL, role='state_staff', state_code='KS')

    with pytest.raises(OperatorExistsError):
        await create_operator(
            rolled_back_sessions, email=_OPERATOR_EMAIL, given_name='Pat', family_name='Morgan'
        )

    accounts = (
        await db_session.scalars(select(User.role).where(col(User.email) == _OPERATOR_EMAIL))
    ).all()
    assert accounts == ['state_staff']


async def test_the_command_creates_the_operator_with_a_lowercased_email_and_exits_zero(
    db_session, rolled_back_sessions
):
    system_user_id = await get_system_user_id(db_session)
    argv = ['create', ' Pat.Morgan@Example.org ', '--given-name', 'Pat', '--family-name', 'Morgan']

    assert await operators.main(argv, rolled_back_sessions) == 0

    row, _audit, _events = await _fetch_operator_records(db_session, _OPERATOR_EMAIL)
    assert row == (_OPERATOR_EMAIL, 'Pat', 'Morgan', 'admin', None, True, {}, system_user_id)


async def test_the_command_exits_one_without_logging_the_email_when_the_email_has_an_account(
    caplog,
):
    """The system user already holds this email, so the command, on its own database connection, writes nothing."""
    argv = ['create', SYSTEM_USER_EMAIL, '--given-name', 'Pat', '--family-name', 'Morgan']

    with caplog.at_level(logging.ERROR, logger='licensing_api.operators'):
        assert await operators.main(argv) == 1

    assert [record.getMessage() for record in caplog.records] == [
        'An account with this email already exists'
    ]


@pytest.mark.parametrize(
    ('argv', 'message'),
    [
        (
            ['create', 'pat.morgan', '--given-name', 'Pat', '--family-name', 'Morgan'],
            "not an email address: 'pat.morgan'",
        ),
        (
            ['create', _OPERATOR_EMAIL, '--given-name', ' ', '--family-name', 'Morgan'],
            "must be 1 to 100 characters: ' '",
        ),
    ],
    ids=['email_without_a_domain', 'blank_given_name'],
)
async def test_the_command_rejects_an_invalid_argument_with_a_usage_error(argv, message, capsys):
    with pytest.raises(SystemExit) as exit_info:
        await operators.main(argv)

    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err
