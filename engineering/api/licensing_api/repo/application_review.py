"""What a state's staff read to review an application that names their state as the state of qualifying license."""

from __future__ import annotations

from sqlalchemy import ColumnElement, and_
from sqlmodel import col

from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)


def is_received_by_state(state_code: str) -> ColumnElement[bool]:
    """Build the condition for the applications a state reviews: those naming it that the PA has submitted (Rule 4 §4.6(a)).

    A draft is the PA's working copy, so the state never sees one.
    """
    return and_(
        col(ParticipationApplication.sql_state_code) == state_code.upper(),
        col(ParticipationApplication.status) != ApplicationStatus.DRAFT,
    )
