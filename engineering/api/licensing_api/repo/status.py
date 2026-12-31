"""Statuses that are worked out each time they are read, and never stored: a license's, a privilege's, and a PA's eligibility.

Each status is a query written here against the models, so a renamed or removed column
fails the type checker and the tests rather than a function in the database. Every time the
API starts, ``db-migrations/post-apply.py`` runs the statements ``status_ddl()`` returns
(ADR-0005), which replace the database's functions and views with these queries.

Each function takes the date to evaluate (``as_of``); each view evaluates it as of
``compact_today()`` in the reference time zone (ADR-0006). To ask "as of" another
date, query the function, e.g. ``SELECT * FROM privilege_status_on(:as_of)``.
End dates are inclusive.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Date,
    Exists,
    Interval,
    Select,
    and_,
    case,
    cast,
    exists,
    false,
    func,
    literal_column,
    null,
    or_,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped
from sqlmodel import Field, SQLModel, col, select

from licensing_api.repo.adverse_action import AdverseAction, AdverseActionTarget
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.privilege import AdministratorStatus, Privilege
from licensing_api.repo.qualifying_license import LicenseStatus, QualifyingLicense

# The SQL functions' parameter: the day being evaluated.
AS_OF: ColumnElement[date] = literal_column('as_of', Date)


class LicenseComputedStatus(StrEnum):
    """The statuses ``QualifyingLicenseStatus`` reports: the state's reported statuses, plus ``encumbered``."""

    ACTIVE = 'active'
    EXPIRED = 'expired'
    LAPSED = 'lapsed'
    INACTIVE = 'inactive'
    TERMINATED = 'terminated'
    ENCUMBERED = 'encumbered'


class PrivilegeComputedStatus(StrEnum):
    """What a privilege's holder and the public see, in order of precedence."""

    INACTIVE = 'inactive'
    EXPIRED = 'expired'
    ENCUMBERED = 'encumbered'
    ACTIVE = 'active'


class PublicPrivilegeStatus(StrEnum):
    """What public verification shows.

    An encumbered privilege is ``inactive``: the public never learns that an adverse
    action exists, public or not (Rule 4 §4.5(c)).
    """

    ACTIVE = 'active'
    EXPIRED = 'expired'
    INACTIVE = 'inactive'


PUBLIC_STATUS_BY_COMPUTED_STATUS: Mapping[PrivilegeComputedStatus, PublicPrivilegeStatus] = {
    PrivilegeComputedStatus.ACTIVE: PublicPrivilegeStatus.ACTIVE,
    PrivilegeComputedStatus.EXPIRED: PublicPrivilegeStatus.EXPIRED,
    PrivilegeComputedStatus.ENCUMBERED: PublicPrivilegeStatus.INACTIVE,
    PrivilegeComputedStatus.INACTIVE: PublicPrivilegeStatus.INACTIVE,
}


class QualifyingLicenseStatus(SQLModel, table=True):
    """A qualifying license's status today: terminated, the state's non-active status, expired, encumbered, or active."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'v_qualifying_license_status'  # type: ignore[assignment]

    qualifying_license_id: int = Field(primary_key=True, foreign_key='qualifying_licenses.id')
    status: str


class PrivilegeStatus(SQLModel, table=True):
    """A privilege's status today. ``status_reason`` is the deactivation reason when ``inactive``."""

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'v_privilege_status'  # type: ignore[assignment]

    privilege_id: int = Field(primary_key=True, foreign_key='privileges.id')
    status: str
    status_reason: str | None = None


class CompactEligibility(SQLModel, table=True):
    """Whether a practitioner is within the two-year bar today (ML §4.A.8).

    ``eligible_again_on`` is NULL while an adverse action against a qualifying
    license is still in force with no end date, or when the PA has never been barred.
    """

    # SQLModel defines __tablename__ as a declared_attr method; assigning a string is its documented way to name a table.
    __tablename__ = 'v_compact_eligibility'  # type: ignore[assignment]

    practitioner_id: int = Field(primary_key=True, foreign_key='practitioners.id')
    is_barred: bool
    eligible_again_on: date | None = None


def _adverse_action_in_force_against(
    target_column: Mapped[int | None], target_id: Mapped[int | None]
) -> Exists:
    """Build the condition that an adverse action against a license or privilege is in force on ``as_of``: it has started and not yet ended.

    ``target_column`` is the adverse action column that points at the license or the
    privilege, and ``target_id`` the ID column of the license or privilege being checked.
    """
    return exists().where(
        target_column == target_id,
        col(AdverseAction.effective_from) <= AS_OF,
        or_(
            col(AdverseAction.effective_until).is_(None),
            col(AdverseAction.effective_until) >= AS_OF,
        ),
    )


def qualifying_license_status_query() -> Select[Any]:
    """Build the query that returns ``(qualifying_license_id, status)`` for every qualifying license.

    The status is the first case below that applies.

    The state's reported status is always its latest, whatever ``as_of`` is; ``as_of`` is
    compared only with the dates.
    """
    license = QualifyingLicense
    status = case(
        # The PA's voluntary termination ends the license (Rule 3 §3.6(a)).
        (
            and_(col(license.terminated_on).is_not(None), col(license.terminated_on) <= AS_OF),
            LicenseComputedStatus.TERMINATED.value,
        ),
        # The state verifies and submits the license's status (Rule 4 §4.3(c)(11)).
        (
            col(license.state_reported_status) != LicenseStatus.ACTIVE.value,
            col(license.state_reported_status),
        ),
        # The state also submits the license's expiration date (Rule 4 §4.3(c)(11)).
        (
            and_(col(license.expires_on).is_not(None), AS_OF > col(license.expires_on)),
            LicenseComputedStatus.EXPIRED.value,
        ),
        # A qualifying license is unrestricted (ML §2.R); an adverse action restricts it (ML §2.A).
        (
            _adverse_action_in_force_against(
                col(AdverseAction.qualifying_license_id), col(license.id)
            ),
            LicenseComputedStatus.ENCUMBERED.value,
        ),
        else_=LicenseComputedStatus.ACTIVE.value,
    )
    return select(col(license.id), status)


def privilege_status_query() -> Select[Any]:
    """Build the query that returns ``(privilege_id, status, status_reason)`` for every privilege.

    The status is the first case below that applies.

    An adverse action against the qualifying license reaches privileges through the
    code that deactivates them when it is reported (ADR-0005), not through this query.
    """
    privilege = Privilege
    is_inactive = col(privilege.administrator_status) == AdministratorStatus.INACTIVE.value
    status = case(
        (is_inactive, PrivilegeComputedStatus.INACTIVE.value),
        # ``expires_on`` is the license's expiry date when the PA applied; renewing the license
        # does not move it (Rule 3 §3.5(a)).
        (AS_OF > col(privilege.expires_on), PrivilegeComputedStatus.EXPIRED.value),
        # A privilege is valid unless an adverse action terminates it (ML §4.B).
        (
            _adverse_action_in_force_against(col(AdverseAction.privilege_id), col(privilege.id)),
            PrivilegeComputedStatus.ENCUMBERED.value,
        ),
        else_=PrivilegeComputedStatus.ACTIVE.value,
    )
    reason = case((is_inactive, col(privilege.deactivation_reason)), else_=null())
    return select(col(privilege.id), status, reason)


def compact_eligibility_query() -> Select[Any]:
    """Build the query that returns ``(practitioner_id, is_barred, eligible_again_on)`` for every practitioner: the two-year bar (ML §4.A.8).

    A PA is barred while an adverse action against a qualifying license is in force,
    and for two years from "the date on which the License ... is no longer limited or
    restricted". ``effective_until`` is the last restricted day, so that date is the
    day after it. ``eligible_again_on`` is NULL while any such action has no end date.
    Actions that start after ``as_of``, and actions against a privilege, do not bar.
    """
    action = AdverseAction
    started = (
        select(
            col(action.practitioner_id).label('practitioner_id'),
            cast(
                col(action.effective_until) + 1 + literal_column("INTERVAL '2 years'", Interval),
                Date,
            ).label('bar_ends_on'),
            col(action.effective_until).is_(None).label('is_open_ended'),
        )
        .where(
            col(action.against) == AdverseActionTarget.QUALIFYING_LICENSE.value,
            col(action.effective_from) <= AS_OF,
        )
        .cte('started')
    )
    per_practitioner = (
        select(
            started.c.practitioner_id,
            func.bool_or(started.c.is_open_ended).label('has_open_ended'),
            func.max(started.c.bar_ends_on).label('latest_bar_end'),
        )
        .group_by(started.c.practitioner_id)
        .cte('per_practitioner')
    )
    practitioner_id = col(Practitioner.id)
    return select(
        practitioner_id,
        func.coalesce(
            or_(per_practitioner.c.has_open_ended, AS_OF < per_practitioner.c.latest_bar_end),
            false(),
        ),
        case((per_practitioner.c.has_open_ended, null()), else_=per_practitioner.c.latest_bar_end),
    ).outerjoin(per_practitioner, per_practitioner.c.practitioner_id == practitioner_id)


@dataclass(frozen=True)
class StatusFunction:
    """A computed-status SQL function and the view that evaluates it as of today."""

    name: str
    returns: str
    query: Callable[[], Select[Any]]
    view: str
    view_columns: str


STATUS_FUNCTIONS = (
    StatusFunction(
        name='qualifying_license_status_on',
        returns='qualifying_license_id BIGINT, status TEXT',
        query=qualifying_license_status_query,
        view='v_qualifying_license_status',
        view_columns='qualifying_license_id, status',
    ),
    StatusFunction(
        name='privilege_status_on',
        returns='privilege_id BIGINT, status TEXT, status_reason TEXT',
        query=privilege_status_query,
        view='v_privilege_status',
        view_columns='privilege_id, status, status_reason',
    ),
    StatusFunction(
        name='compact_eligibility_on',
        returns='practitioner_id BIGINT, is_barred BOOLEAN, eligible_again_on DATE',
        query=compact_eligibility_query,
        view='v_compact_eligibility',
        view_columns='practitioner_id, is_barred, eligible_again_on',
    ),
)


def get_function_body_sql(function: StatusFunction) -> str:
    """Return the function's query as SQL text, which becomes the body of the function in Postgres."""
    compiled = function.query().compile(
        dialect=postgresql.dialect(), compile_kwargs={'literal_binds': True}
    )
    return f'\n{compiled}\n'


def status_ddl() -> list[str]:
    """Return the ``CREATE OR REPLACE`` statements that define every status function, then every view, in the database.

    ``CREATE OR REPLACE`` keeps anything that depends on them. It cannot change a
    function's output columns: that change needs a migration that drops the view and
    the function first.
    """
    functions = [
        f'CREATE OR REPLACE FUNCTION {f.name}(as_of DATE) RETURNS TABLE ({f.returns}) '
        f'LANGUAGE sql STABLE AS $body${get_function_body_sql(f)}$body$'
        for f in STATUS_FUNCTIONS
    ]
    views = [
        f'CREATE OR REPLACE VIEW {f.view} AS SELECT {f.view_columns} FROM {f.name}(compact_today())'
        for f in STATUS_FUNCTIONS
    ]
    return functions + views


async def get_qualifying_license_status(
    session: AsyncSession, qualifying_license_id: int | None
) -> LicenseComputedStatus:
    """Return whether a saved license is in effect today, read from the license status view.

    The view has a row for every saved license.
    """
    statement = select(QualifyingLicenseStatus.status).where(
        col(QualifyingLicenseStatus.qualifying_license_id) == qualifying_license_id
    )
    return LicenseComputedStatus((await session.execute(statement)).scalar_one())
