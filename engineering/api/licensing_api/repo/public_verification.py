"""Queries for public verification: who the public may find, and their privileges.

They return whole rows, as every repo module does. What leaves the API is decided
by the response models in ``routes/public_verification.py``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, exists, func
from sqlalchemy import select as select_columns
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.state import State
from licensing_api.repo.status import PrivilegeComputedStatus, PrivilegeStatus

# The fields a list of holders may be sorted by. Sorting ignores case, as the name search does.
HOLDER_SORT_COLUMNS: Mapping[str, ColumnElement[Any]] = {
    'last_name': func.lower(col(Practitioner.legal_last_name)),
    'first_name': func.lower(col(Practitioner.legal_first_name)),
}
HOLDER_TIEBREAKER_COLUMN: Mapped[UUID] = col(Practitioner.public_id)


def select_privilege_holders() -> SelectOfScalar[Practitioner]:
    """Build the query for every PA the public may find.

    These are the PAs who hold a privilege, active or not, and have a name and a state of
    qualifying license on record.
    """
    return select(Practitioner).where(
        exists().where(col(Privilege.practitioner_id) == col(Practitioner.id)),
        col(Practitioner.legal_first_name).is_not(None),
        col(Practitioner.legal_last_name).is_not(None),
        col(Practitioner.current_qualifying_license_state_code).is_not(None),
    )


def select_privilege_holders_by_name(
    first_name: str, last_name: str
) -> SelectOfScalar[Practitioner]:
    """Build the query for privilege holders whose first and last names both equal the ones given, ignoring case.

    Only a whole name matches: ``Sam`` does not find ``Samantha``.
    """
    return select_privilege_holders().where(
        func.lower(col(Practitioner.legal_last_name)) == last_name.lower(),
        func.lower(col(Practitioner.legal_first_name)) == first_name.lower(),
    )


def select_privilege_holders_by_privilege_number(number: str) -> SelectOfScalar[Practitioner]:
    """Build the query for the holder of the privilege with exactly this number."""
    return select_privilege_holders().where(
        exists().where(
            col(Privilege.practitioner_id) == col(Practitioner.id),
            col(Privilege.privilege_number) == number,
        )
    )


async def get_privilege_holder_by_public_id(
    session: AsyncSession, public_id: UUID
) -> Practitioner | None:
    """Return the privilege holder with this ``public_id``, or None when there is no such practitioner or they hold no privilege."""
    return await session.scalar(
        select_privilege_holders().where(col(Practitioner.public_id) == public_id)
    )


async def get_privilege_states_by_practitioner(
    session: AsyncSession, practitioners: Sequence[Practitioner]
) -> dict[int, set[str]]:
    """Return, for each of these PAs, the codes of the states they hold a privilege in, keyed by practitioner ID."""
    statement = select_columns(
        col(Privilege.practitioner_id), col(Privilege.remote_state_code)
    ).where(col(Privilege.practitioner_id).in_([p.id for p in practitioners]))
    held: dict[int, set[str]] = {}
    for practitioner_id, state_code in (await session.execute(statement)).tuples():
        held.setdefault(practitioner_id, set()).add(state_code)
    return held


async def get_privileges_with_status(
    session: AsyncSession, practitioner: Practitioner
) -> list[tuple[Privilege, PrivilegeComputedStatus]]:
    """Return every privilege this PA holds, each paired with its status today."""
    statement = (
        select_columns(Privilege, col(PrivilegeStatus.status))
        .join(PrivilegeStatus, col(PrivilegeStatus.privilege_id) == col(Privilege.id))
        .where(col(Privilege.practitioner_id) == practitioner.id)
    )
    return [
        (privilege, PrivilegeComputedStatus(status))
        for privilege, status in (await session.execute(statement)).tuples()
    ]


async def get_state_names_by_code(session: AsyncSession) -> dict[str, str]:
    """Return every state's name, keyed by its two-letter code."""
    rows = await session.execute(select_columns(col(State.code), col(State.name)))
    return dict(rows.tuples().all())
