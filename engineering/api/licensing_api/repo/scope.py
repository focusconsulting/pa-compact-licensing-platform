"""Which PAs a state is related to, and so may see (Rule 4 §4.6(a), ADR-0021).

Each predicate is an ``EXISTS`` correlated on ``practitioner_id``, a column of the route's
query naming the PA, so a record outside the caller's state is never loaded and answers ``404``
(constitution Principle II). The column must belong to a table in that query's ``FROM``:
otherwise SQLAlchemy adds the table to the subquery instead, and every row matches. Each
subquery reads an alias, so it still correlates when that query reads the same table. A
relationship, once formed, persists: denial, withdrawal, and expiry keep it.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, exists, or_, select
from sqlalchemy.orm import aliased
from sqlmodel import col

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.qualifying_license import QualifyingLicense


def has_applied_through(
    state_code: str, practitioner_id: ColumnElement[int]
) -> ColumnElement[bool]:
    """The PA has applied with ``state_code`` as their state of qualifying license, past a draft.

    Withdrawal or denial since does not undo it: the state still needs the record (ADR-0021).
    """
    application = aliased(ParticipationApplication)
    return exists(
        select(1).where(
            col(application.practitioner_id) == practitioner_id,
            col(application.sql_state_code) == state_code.upper(),
            col(application.status) != ApplicationStatus.DRAFT,
        )
    )


def has_submitted_privilege_request_to(
    state_code: str, practitioner_id: ColumnElement[int]
) -> ColumnElement[bool]:
    """The PA has submitted a privilege request to ``state_code``; every privilege comes from one.

    Payment approval submits it. ``submitted_at``, not status: an unpaid request can be
    withdrawn without the state ever receiving it (FLOW-06).
    """
    request = aliased(PrivilegeRequest)
    return exists(
        select(1).where(
            col(request.practitioner_id) == practitioner_id,
            col(request.remote_state_code) == state_code.upper(),
            col(request.submitted_at).is_not(None),
        )
    )


def holds_license_in(state_code: str, practitioner_id: ColumnElement[int]) -> ColumnElement[bool]:
    """A qualifying license in ``state_code`` is linked to the PA, whatever its status."""
    license = aliased(QualifyingLicense)
    return exists(
        select(1).where(
            col(license.practitioner_id) == practitioner_id,
            col(license.state_code) == state_code.upper(),
        )
    )


def related_to(state_code: str, practitioner_id: ColumnElement[int]) -> ColumnElement[bool]:
    """Any relationship: the PAs whose uniform data set ``state_code`` may see."""
    return or_(
        has_applied_through(state_code, practitioner_id),
        has_submitted_privilege_request_to(state_code, practitioner_id),
        holds_license_in(state_code, practitioner_id),
    )
