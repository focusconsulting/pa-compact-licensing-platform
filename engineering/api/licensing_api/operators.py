"""Creates a system operator (``admin``) from the command line: ``python -m licensing_api.operators create <email> ...``.

Every other staff account is created by someone signed in, through the staff routes. The first
operator in a new environment has no one to create them, so this command does, as the system
user. In AWS it runs as a one-off copy of the scheduled jobs' task: ``just create-operator`` in
``engineering/infrastructure`` starts it.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from licensing_api.config import settings
from licensing_api.context import get_system_context
from licensing_api.logging_config import configure_logging
from licensing_api.permissions import Role
from licensing_api.repo import user as users
from licensing_api.repo.audit_log import write_audit_entry
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.user import User
from licensing_api.routes.staff import Email, Name

logger = logging.getLogger(__name__)

_EMAIL_ADAPTER = TypeAdapter(Email)
_PERSON_NAME_ADAPTER = TypeAdapter(Name)


class EmailTakenError(Exception):
    """An account with the email already exists, in any role."""


async def create_operator(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    email: str,
    given_name: str,
    family_name: str,
) -> User:
    """Create an active system operator, recorded as made by the system user, and return them.

    The ``user.invited`` event has the Worker create them in Cognito, which emails them a
    temporary password, as it does for staff the routes create. Raises ``EmailTakenError`` when
    any account already has ``email``.
    """
    async with session_factory() as session, session.begin():
        if await users.is_email_taken(session, email):
            raise EmailTakenError('An account with this email already exists')
        return await _add_operator_with_audit_entry_and_invitation(
            session, email=email, given_name=given_name, family_name=family_name
        )


async def _add_operator_with_audit_entry_and_invitation(
    session: AsyncSession, *, email: str, given_name: str, family_name: str
) -> User:
    ctx = await get_system_context(session)
    operator = await users.create_user(
        session,
        ctx,
        email=email,
        given_name=given_name,
        family_name=family_name,
        role=Role.ADMIN,
        state_code=None,
        permissions={},
    )
    after = {'role': Role.ADMIN.value, 'state_code': None, 'permissions': {}}
    await write_audit_entry(session, ctx, 'user.created', operator, after=after)
    await emit_event(session, ctx, EventType.USER_INVITED, operator)
    return operator


def _parse_email(value: str) -> str:
    """Return ``value`` as the routes store an email: trimmed and lowercased. Raises argparse's error when it is not an email address."""
    try:
        return _EMAIL_ADAPTER.validate_python(value)
    except ValidationError:
        raise argparse.ArgumentTypeError(f'not an email address: {value!r}') from None


def _parse_person_name(value: str) -> str:
    """Return ``value`` trimmed. Raises argparse's error unless it is 1 to 100 characters."""
    try:
        return _PERSON_NAME_ADAPTER.validate_python(value)
    except ValidationError:
        raise argparse.ArgumentTypeError(f'must be 1 to 100 characters: {value!r}') from None


def _build_argument_parser() -> argparse.ArgumentParser:
    """Build the parser for the ``create`` command and its email and name arguments."""
    parser = argparse.ArgumentParser(prog='python -m licensing_api.operators')
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create', help='Create a system operator and email an invitation')
    create.add_argument('email', type=_parse_email)
    create.add_argument('--given-name', type=_parse_person_name, required=True)
    create.add_argument('--family-name', type=_parse_person_name, required=True)
    return parser


async def main(
    argv: Sequence[str], session_factory: async_sessionmaker[AsyncSession] | None = None
) -> int:
    """Run the command in ``argv``. Returns the process exit code: 0 when the operator was created.

    ``session_factory`` replaces the database connection ``settings`` describe, so tests can
    roll back what the command writes.
    """
    args = _build_argument_parser().parse_args(argv)
    async with _open_database_session_factory(session_factory) as sessions:
        try:
            operator = await create_operator(
                sessions,
                email=args.email,
                given_name=args.given_name,
                family_name=args.family_name,
            )
        except EmailTakenError as error:
            logger.error(str(error))
            return 1
    logger.info(
        'System operator created; the Worker will email their invitation',
        extra={'user_id': operator.id},
    )
    return 0


@asynccontextmanager
async def _open_database_session_factory(
    session_factory: async_sessionmaker[AsyncSession] | None,
) -> AsyncGenerator[async_sessionmaker[AsyncSession]]:
    """Yield the session factory given. When none is given, open one on the configured database
    and close its connections afterwards."""
    if session_factory is not None:
        yield session_factory
        return
    engine = create_async_engine(
        settings.db_url, pool_pre_ping=True, connect_args=settings.db_connect_args
    )
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


if __name__ == '__main__':
    # Run from the imported module, so log records name it rather than '__main__'.
    import licensing_api.operators as entry_point

    configure_logging()
    sys.exit(asyncio.run(entry_point.main(sys.argv[1:])))
