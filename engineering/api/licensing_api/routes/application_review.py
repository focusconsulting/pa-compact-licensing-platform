"""Routes for a state's staff to review the applications naming it as the state of qualifying license."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.consts import StateCodeInPath
from licensing_api.days import (
    compact_date_at,
    days_between,
    get_compact_today,
    get_reference_time_zone,
)
from licensing_api.dependencies import get_db_session
from licensing_api.information_request import get_latest_information_request, get_resubmit_by_date
from licensing_api.permissions import Permission, require
from licensing_api.repo.application_review import is_received_by_state
from licensing_api.repo.pagination import paginate
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.user import User
from licensing_api.responses import Paged, PageQuery, example, page_query

states = APIRouter(prefix='/applications')

Session = Annotated[AsyncSession, Depends(get_db_session)]

_UNDECIDED_STATUSES = (ApplicationStatus.SUBMITTED, ApplicationStatus.INFO_REQUESTED)
_DECIDED_STATUSES = (
    ApplicationStatus.ELIGIBLE,
    ApplicationStatus.DENIED,
    ApplicationStatus.ELIGIBILITY_WITHDRAWN,
    ApplicationStatus.SUPERSEDED,
)
_EXAMPLE_ROW: dict[str, Any] = {
    'id': '3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36',
    'practitioner_id': '5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37',
    'name': 'Jordan Sample',
    'status': ApplicationStatus.SUBMITTED,
    'opened_at': '2026-10-14T15:04:05Z',
    'age_days': 6,
    'requested_at': None,
    'resubmit_by': None,
    'days_left': None,
    'decided_at': None,
}


class ApplicationRowOut(BaseModel):
    """One application in a state's list.

    ``age_days`` counts from the day the state received it. While the application waits on the
    PA, ``requested_at`` is when the state asked, ``resubmit_by`` the last day it must have the
    answer (Rule 3 §3.7(a)(1)), and ``days_left`` the days until then; all three are null otherwise.
    """

    model_config = ConfigDict(json_schema_extra=example(**_EXAMPLE_ROW))

    id: UUID
    practitioner_id: UUID
    name: str
    status: ApplicationStatus
    opened_at: datetime
    age_days: int
    requested_at: datetime | None
    resubmit_by: date | None
    days_left: int | None
    decided_at: datetime | None


@states.get(
    '',
    name="List a state's applications to review",
    description=(
        'The applications naming this state as the state of qualifying license that it has not '
        'decided: submitted, or waiting on the PA. Oldest first by default.'
    ),
)
async def list_applications_to_review(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.READ_GENERAL, state_param='state_code')],
    query: Annotated[PageQuery, page_query('opened_at', default_sort='opened_at')],
    session: Session,
) -> Paged[ApplicationRowOut]:
    """Return one page of the applications waiting on this state or on the PA."""
    return await _list_applications_in_statuses(session, state_code, _UNDECIDED_STATUSES, query)


@states.get(
    '/decided',
    name="List a state's decided applications",
    description=(
        'The applications this state found eligible or not eligible, including those whose '
        'eligibility later ended. Newest decision first by default. It is a list of its own, '
        'not a filter on the list to review, because the two are ordered differently.'
    ),
)
async def list_decided_applications(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.READ_GENERAL, state_param='state_code')],
    query: Annotated[PageQuery, page_query('decided_at', default_sort='-decided_at')],
    session: Session,
) -> Paged[ApplicationRowOut]:
    """Return one page of the applications this state has decided."""
    return await _list_applications_in_statuses(session, state_code, _DECIDED_STATUSES, query)


async def _list_applications_in_statuses(
    session: AsyncSession,
    state_code: str,
    statuses: tuple[ApplicationStatus, ...],
    query: PageQuery,
) -> Paged[ApplicationRowOut]:
    statement = select(ParticipationApplication).where(
        is_received_by_state(state_code), col(ParticipationApplication.status).in_(statuses)
    )
    applications, total = await paginate(
        session,
        statement,
        query,
        columns={
            'opened_at': col(ParticipationApplication.opened_at),
            'decided_at': col(ParticipationApplication.decided_at),
        },
        tiebreaker=col(ParticipationApplication.id),
    )
    rows = await _build_application_rows(session, applications)
    return Paged(data=rows, page=query.build_page(total))


async def _build_application_rows(
    session: AsyncSession, applications: list[ParticipationApplication]
) -> list[ApplicationRowOut]:
    practitioners = await _get_practitioners_by_id(
        session, {application.practitioner_id for application in applications}
    )
    today = await get_compact_today(session)
    time_zone = await get_reference_time_zone(session)
    return [
        ApplicationRowOut(
            **await _build_application_row_fields(
                session, application, practitioners[application.practitioner_id], today, time_zone
            )
        )
        for application in applications
    ]


async def _get_practitioners_by_id(
    session: AsyncSession, practitioner_ids: set[int]
) -> dict[int, Practitioner]:
    statement = select(Practitioner).where(col(Practitioner.id).in_(practitioner_ids))
    practitioners = (await session.scalars(statement)).all()
    return {p.id: p for p in practitioners}  # type: ignore[misc]  # a loaded practitioner has its id


async def _build_application_row_fields(
    session: AsyncSession,
    application: ParticipationApplication,
    practitioner: Practitioner,
    today: date,
    time_zone: ZoneInfo,
) -> dict[str, Any]:
    opened_at: datetime = application.opened_at  # type: ignore[assignment]  # the database requires a received date on every application that is not a draft
    application_id: int = application.id  # type: ignore[assignment]  # a loaded application has its id
    requested_at = resubmit_by = None
    if application.status == ApplicationStatus.INFO_REQUESTED:
        request = await get_latest_information_request(session, application_id)
        requested_at = request.took_effect_at  # type: ignore[union-attr]  # an application waiting on the PA always has the request that put it there
        resubmit_by = get_resubmit_by_date(opened_at, time_zone)
    return {
        'id': application.public_id,
        'practitioner_id': practitioner.public_id,
        'name': _join_names(practitioner.legal_first_name, practitioner.legal_last_name),
        'status': application.status,
        'opened_at': opened_at,
        'age_days': days_between(compact_date_at(opened_at, time_zone), today),
        'requested_at': requested_at,
        'resubmit_by': resubmit_by,
        'days_left': days_between(today, resubmit_by) if resubmit_by else None,
        'decided_at': application.decided_at,
    }


def _join_names(*parts: str | None) -> str:
    return ' '.join(part for part in parts if part)
