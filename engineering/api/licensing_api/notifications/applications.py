"""Email for practitioner and application events.

Each event's ``aggregate_id`` is the ID of the practitioner or the application it is about.
Emails link to the sign-in page and never quote a note a state wrote: an email about a request
for information says only that a request is waiting.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import and_, col, or_, select

from licensing_api.context import ChangeContext
from licensing_api.days import compact_date_at, get_reference_time_zone
from licensing_api.events import handler
from licensing_api.information_request import get_resubmit_by_date
from licensing_api.notifications.recipients import (
    get_commission_ops_recipients,
    get_practitioner_recipient_from_id,
    get_state_contact_recipients,
    get_state_name,
    queue_email_to_recipients,
)
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.participation_application import (
    ParticipationApplication,
    get_received_at,
)
from licensing_api.repo.practitioner import Practitioner, join_name_parts
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.reference import RefDenialReason
from licensing_api.repo.state_contact import ContactPurpose
from licensing_api.repo.user import get_state_staff_user_ids


async def _get_application_for_event(
    session: AsyncSession, event: DomainEvent
) -> ParticipationApplication:
    """Return the application ``event`` is about."""
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.id) == event.aggregate_id
    )
    return (await session.scalars(statement)).one()


@handler('notifications.send_welcome', EventType.PRACTITIONER_REGISTERED)
async def send_welcome(session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
    """Welcome a newly registered PA."""
    if event.aggregate_id is None:
        raise ValueError(f'{event.type} event {event.event_id} has no aggregate_id')
    pa = await get_practitioner_recipient_from_id(session, event.aggregate_id)
    await queue_email_to_recipients(
        session, ctx, event, 'welcome', [pa.recipient], {'first_name': pa.first_name}
    )


@handler('notifications.send_application_submitted', EventType.APPLICATION_SUBMITTED)
async def send_application_submitted(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Confirm to the PA, and tell the state of qualifying license, that an application arrived."""
    application = await _get_application_for_event(session, event)
    pa = await get_practitioner_recipient_from_id(session, application.practitioner_id)
    context = {
        'state_name': await get_state_name(session, application.qualifying_license_state_code)
    }
    pa_context = context | {'first_name': pa.first_name}
    await queue_email_to_recipients(
        session, ctx, event, 'application_submitted', [pa.recipient], pa_context
    )
    licensing_state_contacts = await get_state_contact_recipients(
        session, application.qualifying_license_state_code, ContactPurpose.APPLICATIONS
    )
    # The state's email names the PA and links to the application, so staff open the right one.
    state_context = context | {
        'pa_name': await _get_legal_first_and_last_name(session, application),
        'applied_on': await _format_day_in_reference_time_zone(
            session, get_received_at(application)
        ),
        'application_id': str(application.public_id),
    }
    await queue_email_to_recipients(
        session, ctx, event, 'application_submitted_state', licensing_state_contacts, state_context
    )


@handler('notifications.send_application_info_requested', EventType.APPLICATION_INFO_REQUESTED)
async def send_application_info_requested(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA the state needs more from them, and by when. The email is a link and never quotes the note."""
    application = await _get_application_for_event(session, event)
    pa = await get_practitioner_recipient_from_id(session, application.practitioner_id)
    context = {
        'first_name': pa.first_name,
        'state_name': await get_state_name(session, application.qualifying_license_state_code),
        'resubmit_by': await _get_last_day_to_answer(session, application),
    }
    await queue_email_to_recipients(
        session, ctx, event, 'application_info_requested', [pa.recipient], context
    )


@handler('notifications.send_application_resubmitted', EventType.APPLICATION_RESUBMITTED)
async def send_application_resubmitted(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the state of qualifying license the PA answered its request."""
    application = await _get_application_for_event(session, event)
    licensing_state_contacts = await get_state_contact_recipients(
        session, application.qualifying_license_state_code, ContactPurpose.APPLICATIONS
    )
    context = {
        'state_name': await get_state_name(session, application.qualifying_license_state_code)
    }
    await queue_email_to_recipients(
        session, ctx, event, 'application_resubmitted_state', licensing_state_contacts, context
    )


@handler(
    'notifications.send_application_decided',
    EventType.APPLICATION_ELIGIBLE,
    EventType.APPLICATION_DENIED,
)
async def send_application_decided(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA and the Commission the state's decision; a denial names its reason and the appeal route."""
    application = await _get_application_for_event(session, event)
    pa = await get_practitioner_recipient_from_id(session, application.practitioner_id)
    licensing_state_name = await get_state_name(session, application.qualifying_license_state_code)
    eligible = event.type == EventType.APPLICATION_ELIGIBLE
    context: dict[str, object] = {
        'first_name': pa.first_name,
        'state_name': licensing_state_name,
        # The database requires a decision date on every decided application.
        'decided_on': await _format_day_in_reference_time_zone(
            session, cast(datetime, application.decided_at)
        ),
    }
    if eligible:
        context['applied_on'] = await _format_day_in_reference_time_zone(
            session, get_received_at(application)
        )
    else:
        context['denial_reason'] = await _get_denial_reason_label(session, application)
    template = 'application_eligible' if eligible else 'application_denied'
    await queue_email_to_recipients(session, ctx, event, template, [pa.recipient], context)
    commission = {'state_name': licensing_state_name, 'eligible': eligible}
    await queue_email_to_recipients(
        session,
        ctx,
        event,
        'application_decided_commission',
        get_commission_ops_recipients(),
        commission,
    )


async def _format_day_in_reference_time_zone(session: AsyncSession, instant: datetime) -> str:
    """Return the calendar day of ``instant`` in the system's reference time zone, as ``YYYY-MM-DD``."""
    time_zone = await get_reference_time_zone(session)
    return compact_date_at(instant, time_zone).isoformat()


async def _get_last_day_to_answer(
    session: AsyncSession, application: ParticipationApplication
) -> str:
    """Return the last day the state must have what it asked the PA for, as ``YYYY-MM-DD``."""
    # The state asks only about an application it received, so opened_at is set.
    opened_at = cast(datetime, application.opened_at)
    return get_resubmit_by_date(opened_at, await get_reference_time_zone(session)).isoformat()


async def _get_legal_first_and_last_name(
    session: AsyncSession, application: ParticipationApplication
) -> str:
    """Return the legal first and last name of the PA who made the application, as one string."""
    practitioner = await session.get_one(Practitioner, application.practitioner_id)
    return join_name_parts(practitioner.legal_first_name, practitioner.legal_last_name)


async def _get_denial_reason_label(
    session: AsyncSession, application: ParticipationApplication
) -> str:
    """Return the words the PA is shown for the reason a denied application was denied."""
    # The database requires a reason on every denied application.
    statement = select(col(RefDenialReason.label)).where(
        col(RefDenialReason.code) == application.denial_reason_code
    )
    return (await session.scalars(statement)).one()


@handler('notifications.send_application_withdrawn', EventType.APPLICATION_WITHDRAWN)
async def send_application_withdrawn(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA and the state of qualifying license that the application was withdrawn.

    When the state withdrew it, only the PA is told, and the email says why.
    """
    application = await _get_application_for_event(session, event)
    # Every event is recorded with the user whose change caused it.
    withdrawn_by = cast(int, event.actor_user_id)
    if await get_state_staff_user_ids(session, {withdrawn_by}):
        await _send_withdrawn_as_incomplete(session, ctx, event, application)
        return
    pa = await get_practitioner_recipient_from_id(session, application.practitioner_id)
    context = {
        'state_name': await get_state_name(session, application.qualifying_license_state_code)
    }
    pa_context = context | {'first_name': pa.first_name}
    await queue_email_to_recipients(
        session, ctx, event, 'application_withdrawn', [pa.recipient], pa_context
    )
    licensing_state_contacts = await get_state_contact_recipients(
        session, application.qualifying_license_state_code, ContactPurpose.APPLICATIONS
    )
    await queue_email_to_recipients(
        session, ctx, event, 'application_withdrawn_state', licensing_state_contacts, context
    )


async def _send_withdrawn_as_incomplete(
    session: AsyncSession,
    ctx: ChangeContext,
    event: DomainEvent,
    application: ParticipationApplication,
) -> None:
    pa = await get_practitioner_recipient_from_id(session, application.practitioner_id)
    context = {
        'first_name': pa.first_name,
        'state_name': await get_state_name(session, application.qualifying_license_state_code),
        'resubmit_by': await _get_last_day_to_answer(session, application),
    }
    await queue_email_to_recipients(
        session, ctx, event, 'application_withdrawn_incomplete', [pa.recipient], context
    )


@handler('notifications.send_eligibility_withdrawn', EventType.APPLICATION_ELIGIBILITY_WITHDRAWN)
async def send_eligibility_withdrawn(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA, and each remote state where they hold a privilege, that compact eligibility was withdrawn.

    Withdrawing eligibility deactivates the PA's privileges, which may already have happened, so
    a remote state is told if its privilege is active or was deactivated by this withdrawal
    (Rule 3 §3.9). A privilege that an earlier withdrawal deactivated was reported then.
    """
    application = await _get_application_for_event(session, event)
    pa = await get_practitioner_recipient_from_id(session, application.practitioner_id)
    licensing_state_name = await get_state_name(session, application.qualifying_license_state_code)
    await queue_email_to_recipients(
        session,
        ctx,
        event,
        'application_eligibility_withdrawn',
        [pa.recipient],
        {'first_name': pa.first_name, 'state_name': licensing_state_name},
    )
    remote_states = select(col(Privilege.remote_state_code)).where(
        col(Privilege.practitioner_id) == application.practitioner_id,
        or_(
            col(Privilege.administrator_status) == AdministratorStatus.ACTIVE,
            and_(
                col(Privilege.deactivation_reason) == DeactivationReason.ELIGIBILITY_WITHDRAWN,
                col(Privilege.deactivated_at) == application.eligibility_withdrawn_at,
            ),
        ),
    )
    for remote_state in sorted(set((await session.scalars(remote_states)).all())):
        await queue_email_to_recipients(
            session,
            ctx,
            event,
            'application_eligibility_withdrawn_state',
            await get_state_contact_recipients(session, remote_state, ContactPurpose.PRIVILEGES),
            {
                'state_name': licensing_state_name,
                'remote_state_name': await get_state_name(session, remote_state),
            },
        )


APPLICATION_HANDLERS = (
    send_welcome,
    send_application_submitted,
    send_application_info_requested,
    send_application_resubmitted,
    send_application_decided,
    send_application_withdrawn,
    send_eligibility_withdrawn,
)
