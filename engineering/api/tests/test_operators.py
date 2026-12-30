"""Creating a system operator from the command line, as a new environment's first account."""

import logging
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api import operators
from licensing_api.operators import EmailTakenError, create_operator
from licensing_api.repo.audit_log import AuditLogEntry
from licensing_api.repo.user import SYSTEM_USER_EMAIL, User
from tests.event_helpers import fetch_event_types_about_records
from tests.factories import get_system_user_id, make_user

_OPERATOR_EMAIL = 'pat.morgan@example.org'


async def _fetch_operator_records(session: AsyncSession, email: str) -> dict[str, Any]:
    """Return the account with ``email``, the audit entries about it, and the types of the events about it."""
    account = (await session.scalars(select(User).where(col(User.email) == email))).one()
    return {
        'account': _account_fields(account),
        'audit_entries': await _fetch_audit_entries(session, account.id),
        'event_types': await fetch_event_types_about_records(session, account),
    }


def _account_fields(account: User) -> dict[str, Any]:
    """Return the fields of ``account`` that the tests compare, which leaves out its IDs and timestamps."""
    return account.model_dump(
        include={
            'email',
            'given_name',
            'family_name',
            'role',
            'state_code',
            'is_active',
            'permissions',
            'created_by',
        }
    )


async def _fetch_audit_entries(session: AsyncSession, user_id: int) -> list[dict[str, Any]]:
    entries = await session.scalars(
        select(AuditLogEntry).where(
            col(AuditLogEntry.entity_type) == 'users', col(AuditLogEntry.entity_id) == user_id
        )
    )
    return [entry.model_dump(include={'action', 'actor_user_id', 'after'}) for entry in entries]


def _expected_operator_account(system_user_id: int) -> dict[str, Any]:
    """Return the fields ``_account_fields`` gives for Pat Morgan's account: an active system operator, whose role is ``admin``, created by the system user."""
    return {
        'email': _OPERATOR_EMAIL,
        'given_name': 'Pat',
        'family_name': 'Morgan',
        'role': 'admin',
        'state_code': None,
        'is_active': True,
        'permissions': {},
        'created_by': system_user_id,
    }


async def test_creating_an_operator_adds_an_active_admin_with_an_audit_entry_and_an_invitation_event(
    db_session, rolled_back_sessions
):
    system_user_id = await get_system_user_id(db_session)

    await create_operator(
        rolled_back_sessions, email=_OPERATOR_EMAIL, given_name='Pat', family_name='Morgan'
    )

    assert await _fetch_operator_records(db_session, _OPERATOR_EMAIL) == {
        'account': _expected_operator_account(system_user_id),
        'audit_entries': [
            {
                'action': 'user.created',
                'actor_user_id': system_user_id,
                'after': {'role': 'admin', 'state_code': None, 'permissions': {}},
            }
        ],
        'event_types': ['user.invited'],
    }


async def test_creating_an_operator_whose_email_has_an_account_raises_and_adds_nothing(
    db_session, rolled_back_sessions
):
    await make_user(db_session, email=_OPERATOR_EMAIL, role='state_staff', state_code='KS')

    with pytest.raises(EmailTakenError):
        await create_operator(
            rolled_back_sessions, email=_OPERATOR_EMAIL, given_name='Pat', family_name='Morgan'
        )

    accounts = (
        await db_session.scalars(select(User.role).where(col(User.email) == _OPERATOR_EMAIL))
    ).all()
    assert accounts == ['state_staff']


async def test_the_command_trims_and_lowercases_the_email_and_exits_zero(
    db_session, rolled_back_sessions
):
    system_user_id = await get_system_user_id(db_session)
    argv = ['create', ' Pat.Morgan@Example.org ', '--given-name', 'Pat', '--family-name', 'Morgan']

    assert await operators.main(argv, rolled_back_sessions) == 0

    records = await _fetch_operator_records(db_session, _OPERATOR_EMAIL)
    assert records['account'] == _expected_operator_account(system_user_id)


async def test_the_command_exits_one_without_logging_the_email_when_the_email_has_an_account(
    caplog,
):
    """The system user already holds this email, so the command refuses it.

    No session factory is passed, so this also covers the command opening and closing its own
    database connection.
    """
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

    # 2 is the exit code argparse gives a command line it cannot use.
    assert exit_info.value.code == 2
    assert message in capsys.readouterr().err
