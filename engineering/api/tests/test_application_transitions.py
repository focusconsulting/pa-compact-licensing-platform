"""A participation application moves only along APPLICATION_TRANSITIONS, and each move is recorded."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.application_transition import (
    InvalidTransitionError,
    move_application_to_status,
)
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.history import ParticipationApplicationHistory, snapshot_entity
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from tests.event_helpers import fetch_event_types_about_records
from tests.factories import (
    assert_database_rejects,
    get_system_user_id,
    make_application,
    make_eligible_application,
    make_practitioner,
)

_SUBMITTED_AT = datetime(2026, 11, 2, tzinfo=timezone.utc)


async def _fetch_application_history(
    db_session: AsyncSession, application: ParticipationApplication
) -> list[ParticipationApplicationHistory]:
    """Return the history rows written about the application."""
    return list(
        (
            await db_session.scalars(
                select(ParticipationApplicationHistory).where(
                    col(ParticipationApplicationHistory.entity_id) == application.id
                )
            )
        ).all()
    )


async def _submit_draft_application(db_session: AsyncSession) -> ParticipationApplication:
    """Insert a draft application for Kansas and submit it at ``_SUBMITTED_AT``, emitting the submitted event."""
    application = await make_application(
        db_session, await make_practitioner(db_session), qualifying_license_state_code='KS'
    )
    await move_application_to_status(
        db_session,
        ChangeContext(await get_system_user_id(db_session), 'req-move'),
        application,
        ApplicationStatus.SUBMITTED,
        EventType.APPLICATION_SUBMITTED,
        opened_at=_SUBMITTED_AT,
        sworn_name='Sample Practitioner',
        sworn_at=_SUBMITTED_AT,
    )
    return application


async def test_moving_a_draft_straight_to_eligible_raises_invalid_transition(db_session):
    application = await make_application(db_session, await make_practitioner(db_session))
    ctx = ChangeContext(await get_system_user_id(db_session), 'req-move')

    with pytest.raises(InvalidTransitionError, match='draft cannot become eligible'):
        await move_application_to_status(
            db_session, ctx, application, ApplicationStatus.ELIGIBLE, None
        )

    assert application.status == ApplicationStatus.DRAFT


async def test_a_move_given_no_event_writes_history_of_the_changed_fields(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    ctx = ChangeContext(await get_system_user_id(db_session), 'req-move')

    await move_application_to_status(
        db_session,
        ctx,
        application,
        ApplicationStatus.SUPERSEDED,
        None,
        superseded_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )

    [history_row] = await _fetch_application_history(db_session, application)
    assert history_row.updated == {'status': 'superseded', 'superseded_at': '2026-11-01T00:00:00Z'}


async def test_a_move_given_no_event_emits_no_event(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    ctx = ChangeContext(await get_system_user_id(db_session), 'req-move')

    await move_application_to_status(
        db_session,
        ctx,
        application,
        ApplicationStatus.SUPERSEDED,
        None,
        superseded_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
    )

    assert await fetch_event_types_about_records(db_session, application) == []


async def test_submitting_writes_a_first_history_row_holding_every_field_with_a_value(db_session):
    application = await _submit_draft_application(db_session)

    [history_row] = await _fetch_application_history(db_session, application)
    # A first history row has no "previous" and holds every field the application has a value
    # for, not only the fields this move changed.
    assert history_row.previous is None
    assert history_row.updated is not None
    assert history_row.updated == {
        name: value for name, value in snapshot_entity(application).items() if value is not None
    }
    # Two of those fields, checked by value: one the draft already had and one the move set.
    assert (
        history_row.updated['qualifying_license_state_code'],
        history_row.updated['status'],
    ) == (
        'KS',
        'submitted',
    )


async def test_submitting_emits_the_application_submitted_event(db_session):
    application = await _submit_draft_application(db_session)

    assert await fetch_event_types_about_records(db_session, application) == [
        EventType.APPLICATION_SUBMITTED
    ]


async def test_the_database_rejects_a_submitted_application_without_a_sworn_statement(db_session):
    application = await make_application(db_session, await make_practitioner(db_session))
    # The opened time is given in both statements, so only the sworn statement differs.
    submit_statement = (
        "UPDATE participation_applications SET status = 'submitted', opened_at = now()"
    )

    await assert_database_rejects(
        db_session, f'{submit_statement} WHERE id = :id', {'id': application.id}
    )

    await db_session.execute(
        text(f"{submit_statement}, sworn_name = 'Pat Assistant', sworn_at = now() WHERE id = :id"),
        {'id': application.id},
    )
    await db_session.refresh(application)
    assert application.status == ApplicationStatus.SUBMITTED
