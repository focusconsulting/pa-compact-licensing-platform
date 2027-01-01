"""Functions that insert one valid row each, for tests using ``db_session``. Keyword arguments override the row's default fields."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from licensing_api.config import UserPool
from licensing_api.repo.adverse_action import AdverseAction, AdverseActionTarget
from licensing_api.repo.fee import Fee, FeeType
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.qualifying_license import LicenseStatus, QualifyingLicense
from licensing_api.repo.state_contact import ContactPurpose, StateContact
from licensing_api.repo.transaction import Transaction, TransactionLineItem, TransactionStatus
from licensing_api.repo.user import SYSTEM_USER_EMAIL, Role, User


async def get_system_user_id(session: AsyncSession) -> int:
    """Return the ID of the system user, which the Worker and jobs write as."""
    result = await session.execute(select(col(User.id)).where(col(User.email) == SYSTEM_USER_EMAIL))
    return result.scalar_one()


def get_pool_for_role(role: str) -> UserPool:
    """Return the Cognito pool a user in ``role`` signs in to."""
    return UserPool.PA if role == Role.LICENSEE else UserPool.STAFF


def generate_unique_email(label: str = 'user') -> str:
    """Return an ``example.com`` address that starts with ``label`` and that no other test or seeded user has."""
    return f'{label}.{uuid.uuid4().hex}@example.com'


async def make_user(session: AsyncSession, **overrides: Any) -> User:
    """Insert an active user who has never signed in: by default a ``compact_admin`` with no state and a random email."""
    fields: dict[str, Any] = {
        'email': generate_unique_email(),
        'public_id': None,
        'given_name': 'Test',
        'family_name': 'User',
        'role': 'compact_admin',
        'state_code': None,
        'is_active': True,
        'created_by': await get_system_user_id(session),
    }
    fields.update(overrides)
    user = User(**fields)
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


async def assert_database_rejects(
    session: AsyncSession, statement: str, params: dict[str, Any] | None = None
) -> None:
    """Run a SQL statement and assert that the database rejects it.

    Only the statement is rolled back, to a savepoint, so the test can go on using the session.
    """
    with pytest.raises(DBAPIError):
        async with session.begin_nested():
            await session.execute(text(statement), params or {})


async def make_practitioner(session: AsyncSession, **overrides: Any) -> Practitioner:
    """Insert a practitioner named Pat Assistant, and the ``licensee`` user they sign in as."""
    system_id = await get_system_user_id(session)
    user = await make_user(session, role='licensee')
    fields: dict[str, Any] = {
        'user_id': user.id,
        'legal_first_name': 'Pat',
        'legal_last_name': 'Assistant',
        'date_of_birth': date(1990, 1, 1),
        'created_by': system_id,
    }
    fields.update(overrides)
    return await _add_and_refresh(session, Practitioner(**fields))


async def make_pa_with_sign_in_email(
    session: AsyncSession, **practitioner_overrides: Any
) -> tuple[str, Practitioner]:
    """Insert a practitioner as ``make_practitioner`` does, and return the email they sign in with and their practitioner record."""
    practitioner = await make_practitioner(session, **practitioner_overrides)
    user = await session.get_one(User, practitioner.user_id)
    return user.email, practitioner


async def make_qualifying_license(
    session: AsyncSession, practitioner: Practitioner, **overrides: Any
) -> QualifyingLicense:
    """Insert a qualifying license for ``practitioner``: by default an active, unrestricted Kansas license that expires on 2027-12-31."""
    fields: dict[str, Any] = {
        'practitioner_id': practitioner.id,
        'state_code': 'KS',
        'license_number': uuid.uuid4().hex[:10],
        'state_reported_status': LicenseStatus.ACTIVE,
        'status_effective_on': date(2024, 1, 1),
        'issued_on': date(2024, 1, 1),
        'expires_on': date(2027, 12, 31),
        'is_unrestricted': True,
        'created_by': await get_system_user_id(session),
    }
    fields.update(overrides)
    return await _add_and_refresh(session, QualifyingLicense(**fields))


async def make_application(
    session: AsyncSession, practitioner: Practitioner, **overrides: Any
) -> ParticipationApplication:
    """Insert an application for ``practitioner``: by default a draft with Kansas as the state of qualifying license.

    An application in any other status also gets the sworn statement the database requires of it.
    """
    fields: dict[str, Any] = {
        'practitioner_id': practitioner.id,
        'qualifying_license_state_code': 'KS',
        'created_by': await get_system_user_id(session),
    }
    fields.update(overrides)
    if fields.get('status', ApplicationStatus.DRAFT) != ApplicationStatus.DRAFT:
        fields.setdefault('sworn_name', 'Sample Practitioner')
        fields.setdefault(
            'sworn_at', fields.get('opened_at') or datetime(2026, 6, 1, tzinfo=timezone.utc)
        )
    return await _add_and_refresh(session, ParticipationApplication(**fields))


async def make_eligible_application(
    session: AsyncSession, practitioner: Practitioner, **overrides: Any
) -> ParticipationApplication:
    """Insert an application that Kansas decided eligible, with a new Kansas license and every field the database requires of an eligible decision."""
    system_id = await get_system_user_id(session)
    license = await make_qualifying_license(session, practitioner)
    decided = datetime(2026, 6, 1, tzinfo=timezone.utc)
    fields: dict[str, Any] = {
        'qualifying_license_id': license.id,
        'status': ApplicationStatus.ELIGIBLE,
        'opened_at': decided,
        'license_verified_at': decided,
        'license_verified_by': system_id,
        'cbc_completed_on': date(2026, 5, 20),
        'decided_at': decided,
        'decided_by': system_id,
    }
    fields.update(overrides)
    return await make_application(session, practitioner, **fields)


async def make_submitted_request(
    session: AsyncSession, application: ParticipationApplication, **overrides: Any
) -> PrivilegeRequest:
    """Insert a privilege request the PA has paid for and the remote state has received: by default to Oklahoma.

    The request records the qualifying license's expiry date at the time it was made, by
    default 2027-12-31, which becomes the privilege's expiry date (Rule 3 §3.5(a)).
    """
    fields: dict[str, Any] = {
        'participation_application_id': application.id,
        'practitioner_id': application.practitioner_id,
        'remote_state_code': 'OK',
        'qualifying_license_id': application.qualifying_license_id,
        'status': PrivilegeRequestStatus.SUBMITTED,
        'ql_expires_on_snapshot': date(2027, 12, 31),
        'submitted_at': datetime(2026, 6, 2, tzinfo=timezone.utc),
        'created_by': await get_system_user_id(session),
    }
    fields.update(overrides)
    return await _add_and_refresh(session, PrivilegeRequest(**fields))


async def make_privilege(
    session: AsyncSession, request: PrivilegeRequest, **overrides: Any
) -> Privilege:
    """Mark ``request`` issued and insert the privilege it granted, which expires on the date the request recorded."""
    system_id = await get_system_user_id(session)
    issued = datetime(2026, 6, 3, tzinfo=timezone.utc)
    request.status = PrivilegeRequestStatus.ISSUED
    request.decided_at = issued
    request.decided_by = system_id
    request.updated_by = system_id
    assert request.ql_expires_on_snapshot is not None
    fields: dict[str, Any] = {
        'privilege_request_id': request.id,
        'practitioner_id': request.practitioner_id,
        'remote_state_code': request.remote_state_code,
        'qualifying_license_id': request.qualifying_license_id,
        'privilege_number': f'PA-{request.remote_state_code}-{uuid.uuid4().hex[:6]}',
        'issued_at': issued,
        'expires_on': request.ql_expires_on_snapshot,
        'created_by': system_id,
    }
    fields.update(overrides)
    return await _add_and_refresh(session, Privilege(**fields))


async def make_issued_privilege(session: AsyncSession, **overrides: Any) -> Privilege:
    """Insert a practitioner, their eligible Kansas application, a submitted request to Oklahoma, and the privilege issued for it. Return the privilege."""
    application = await make_eligible_application(session, await make_practitioner(session))
    request = await make_submitted_request(session, application)
    return await make_privilege(session, request, **overrides)


async def make_adverse_action(
    session: AsyncSession, privilege: Privilege, **overrides: Any
) -> AdverseAction:
    """Insert a suspension that the privilege's remote state reported, in force from 2026-07-01 with no end date.

    By default it is against ``privilege``. For one against a license, override ``against``,
    ``privilege_id``, and ``qualifying_license_id``.
    """
    fields: dict[str, Any] = {
        'practitioner_id': privilege.practitioner_id,
        'reporting_state_code': privilege.remote_state_code,
        'against': AdverseActionTarget.PRIVILEGE,
        'privilege_id': privilege.id,
        'action_type_code': 'suspension',
        'summary': 'Suspended pending review.',
        'ordered_on': date(2026, 7, 1),
        'effective_from': date(2026, 7, 1),
        'created_by': await get_system_user_id(session),
    }
    fields.update(overrides)
    return await _add_and_refresh(session, AdverseAction(**fields))


async def make_state_contact(
    session: AsyncSession, state_code: str, purpose: ContactPurpose, email: str
) -> StateContact:
    """Insert a contact of ``state_code`` with the address ``email``, used for ``purpose``, and return it."""
    return await _add_and_refresh(
        session,
        StateContact(
            state_code=state_code,
            purpose=purpose,
            email=email,
            created_by=await get_system_user_id(session),
        ),
    )


async def make_privilege_fee(
    session: AsyncSession, state_code: str | None, amount_cents: int, effective_from: date
) -> None:
    """Insert the fee charged for a privilege from ``effective_from`` on.

    ``state_code`` is the state the fee is paid to. None makes it the Commission's fee, which
    is charged on every privilege whatever the state.
    """
    session.add(
        Fee(
            state_code=state_code,
            fee_type=FeeType.PRIVILEGE,
            amount_cents=amount_cents,
            effective_from=effective_from,
            created_by=await get_system_user_id(session),
        )
    )
    await session.flush()


async def make_paid_transaction(
    session: AsyncSession,
    fees: list[tuple[PrivilegeRequest, str | None, int]],
    paid_at: datetime = datetime(2026, 6, 2, 14, tzinfo=timezone.utc),
) -> Transaction:
    """Insert a paid checkout charging each ``(request, state the fee is paid to or None for the Commission, cents)`` fee, in that order."""
    system_id = await get_system_user_id(session)
    transaction = await _add_and_refresh(
        session,
        Transaction(
            practitioner_id=fees[0][0].practitioner_id,
            status=TransactionStatus.PAID,
            amount_cents=sum(cents for _, _, cents in fees),
            provider_ref=f'cs_test_{uuid.uuid4().hex}',
            paid_at=paid_at,
            created_by=system_id,
        ),
    )
    for request, state_code, cents in fees:
        session.add(
            TransactionLineItem(
                transaction_id=transaction.id,  # type: ignore[arg-type]  # refreshed above, so it has an id
                privilege_request_id=request.id,  # type: ignore[arg-type]  # an inserted request has an id
                state_code=state_code,
                fee_type=FeeType.PRIVILEGE,
                amount_cents=cents,
                created_by=system_id,
            )
        )
        await session.flush()
    return transaction


async def _add_and_refresh[T](session: AsyncSession, row: T) -> T:
    """Insert ``row`` and read it back, so it has its ID and the values the database set."""
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return row
