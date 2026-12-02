"""A participation application moves only along APPLICATION_TRANSITIONS, and each move is recorded."""

from datetime import datetime, timezone

import pytest
from sqlmodel import col, select

from licensing_api.context import ChangeContext
from licensing_api.repo.application_transition import InvalidTransitionError, move
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import ParticipationApplicationHistory, snapshot
from licensing_api.repo.participation_application import (
    ApplicationStatus,
)
from tests.factories import (
    assert_rejected,
    make_application,
    make_eligible_application,
    make_practitioner,
    system_user_id,
)


async def test_a_move_the_transitions_do_not_allow_is_refused(db_session):
    application = await make_application(db_session, await make_practitioner(db_session))
    ctx = ChangeContext(await system_user_id(db_session), 'req-move')

    with pytest.raises(InvalidTransitionError, match='draft cannot become eligible'):
        await move(db_session, ctx, application, ApplicationStatus.ELIGIBLE, None)

    assert application.status == ApplicationStatus.DRAFT


async def test_a_move_without_an_event_records_only_what_changed(db_session):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    ctx = ChangeContext(await system_user_id(db_session), 'req-move')
    superseded_at = datetime(2026, 11, 1, tzinfo=timezone.utc)

    await move(
        db_session,
        ctx,
        application,
        ApplicationStatus.SUPERSEDED,
        None,
        superseded_at=superseded_at,
    )

    [history] = (
        await db_session.scalars(
            select(ParticipationApplicationHistory).where(
                col(ParticipationApplicationHistory.entity_id) == application.id
            )
        )
    ).all()
    assert set(history.updated) == {'status', 'superseded_at'}


async def test_submitting_records_the_whole_application_and_its_event(db_session):
    application = await make_application(db_session, await make_practitioner(db_session))
    ctx = ChangeContext(await system_user_id(db_session), 'req-move')
    opened_at = datetime(2026, 11, 2, tzinfo=timezone.utc)

    await move(
        db_session,
        ctx,
        application,
        ApplicationStatus.SUBMITTED,
        EventType.APPLICATION_SUBMITTED,
        opened_at=opened_at,
        sworn_name='Sample Practitioner',
        sworn_at=opened_at,
    )

    [history] = (
        await db_session.scalars(
            select(ParticipationApplicationHistory).where(
                col(ParticipationApplicationHistory.entity_id) == application.id
            )
        )
    ).all()
    # A first history row has no "previous" and holds every field the application has a value
    # for, not only the fields this move changed.
    assert history.previous is None
    assert history.updated == {
        name: value for name, value in snapshot(application).items() if value is not None
    }
    assert history.updated['sql_state_code'] == 'KS'
    assert history.updated['status'] == 'submitted'
    events = (
        await db_session.scalars(
            select(DomainEvent.type).where(col(DomainEvent.aggregate_id) == application.id)
        )
    ).all()
    assert events == [EventType.APPLICATION_SUBMITTED]


async def test_only_a_draft_application_may_lack_a_sworn_statement(db_session):
    application = await make_application(db_session, await make_practitioner(db_session))

    await assert_rejected(
        db_session,
        "UPDATE participation_applications SET status = 'submitted', opened_at = now() "
        'WHERE id = :id',
        {'id': application.id},
    )
