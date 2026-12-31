"""Which PAs a state may see: those it has a relationship with (Rule 4 §4.6(a), ADR-0021).

Each function returns a SQL condition. A route that adds it to its query loads no record
outside the caller's state, and answers ``404`` for one (constitution Principle II).

``practitioner_id_column`` is the column of the route's query that holds the PA's ID, such as
``col(Practitioner.id)``. Pass a column of a table the route's query already selects from.

A relationship, once formed, lasts: a denial, a withdrawal, or an expiry does not end it.
"""

from __future__ import annotations

from sqlalchemy import ColumnElement, SQLColumnExpression, exists, or_, select
from sqlalchemy.orm import aliased
from sqlmodel import col

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.qualifying_license import QualifyingLicense


def has_applied_through_state(
    state_code: str, practitioner_id_column: SQLColumnExpression[int | None]
) -> ColumnElement[bool]:
    """Build the condition that the PA has applied with ``state_code`` as their state of qualifying license, and submitted it.

    An application the PA later withdrew, or the state denied, still counts: the state still
    needs the record (ADR-0021).
    """
    application = aliased(ParticipationApplication)
    return exists(
        select(1).where(
            col(application.practitioner_id) == practitioner_id_column,
            col(application.qualifying_license_state_code) == state_code.upper(),
            col(application.status) != ApplicationStatus.DRAFT,
        )
    )


def has_submitted_privilege_request_to_state(
    state_code: str, practitioner_id_column: SQLColumnExpression[int | None]
) -> ColumnElement[bool]:
    """Build the condition that the PA has submitted a privilege request to ``state_code``.

    Every privilege comes from a request, so this also covers a PA who holds a privilege there.
    A request is submitted when its payment is approved. The condition reads ``submitted_at``
    and not the status, because an unpaid request can be withdrawn without the state ever
    receiving it.
    """
    request = aliased(PrivilegeRequest)
    return exists(
        select(1).where(
            col(request.practitioner_id) == practitioner_id_column,
            col(request.remote_state_code) == state_code.upper(),
            col(request.submitted_at).is_not(None),
        )
    )


def holds_license_in_state(
    state_code: str, practitioner_id_column: SQLColumnExpression[int | None]
) -> ColumnElement[bool]:
    """Build the condition that a qualifying license in ``state_code`` is linked to the PA, whatever its status."""
    license = aliased(QualifyingLicense)
    return exists(
        select(1).where(
            col(license.practitioner_id) == practitioner_id_column,
            col(license.state_code) == state_code.upper(),
        )
    )


def practitioner_is_related_to_state(
    state_code: str, practitioner_id_column: SQLColumnExpression[int | None]
) -> ColumnElement[bool]:
    """Build the condition that the PA has any of the three relationships above with ``state_code``, so the state may see the PA's record."""
    return or_(
        has_applied_through_state(state_code, practitioner_id_column),
        has_submitted_privilege_request_to_state(state_code, practitioner_id_column),
        holds_license_in_state(state_code, practitioner_id_column),
    )
