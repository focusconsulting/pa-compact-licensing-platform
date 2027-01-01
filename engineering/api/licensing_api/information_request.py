"""A state's request for more information on an application: when it asked, and the last day it must have the answer.

A request has no table of its own. It is read from the application's history: the history row
that changed the application's status to ``info_requested``. The deadline is counted from the
day the state received the application, not from the request (Rule 3 §3.7(a)(1)).
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.days import add_days, compact_date_at
from licensing_api.repo.history import ParticipationApplicationHistory
from licensing_api.repo.participation_application import ApplicationStatus

RESUBMIT_WITHIN_DAYS = 60


def get_resubmit_by_date(opened_at: datetime, time_zone: ZoneInfo) -> date:
    """Return the last day the state must have the PA's answer: 60 days after the day it received the application.

    ``opened_at`` is when the state received the application. The day is decided in ``time_zone``.
    """
    return add_days(compact_date_at(opened_at, time_zone), RESUBMIT_WITHIN_DAYS)


def is_past_resubmit_by_date(opened_at: datetime, today: date, time_zone: ZoneInfo) -> bool:
    """Return whether the last day to answer has ended. The PA has all of that day, so this is True from the day after it.

    An application still waiting on the PA is then incomplete, and the state may withdraw it.
    """
    return today > get_resubmit_by_date(opened_at, time_zone)


async def get_latest_information_request(
    session: AsyncSession, application_id: int
) -> ParticipationApplicationHistory | None:
    """Return the history row for the state's latest request for information on this application, or None if it never asked.

    On the returned row, ``took_effect_at`` is when the state asked, which is the date the
    dashboard shows. ``changed_at`` is when the request was saved, which is compared with the
    times the PA accepted attestations.
    """
    statement = (
        select(ParticipationApplicationHistory)
        .where(
            col(ParticipationApplicationHistory.entity_id) == application_id,
            col(ParticipationApplicationHistory.updated)['status'].astext
            == ApplicationStatus.INFO_REQUESTED,
        )
        .order_by(
            col(ParticipationApplicationHistory.changed_at).desc(),
            col(ParticipationApplicationHistory.id).desc(),
        )
        .limit(1)
    )
    return (await session.scalars(statement)).one_or_none()


def get_request_note_after_history_row(row: ParticipationApplicationHistory) -> str | None:
    """Return the state's request note as it was after this history row's change, so each request shows its own note.

    A history row's ``updated`` holds only the fields that changed. A request that repeats
    the words of the last note therefore has the note in ``previous``, not in ``updated``.
    """
    after = {**(row.previous or {}), **(row.updated or {})}
    return None if 'request_note' in (row.removed or {}) else after.get('request_note')
