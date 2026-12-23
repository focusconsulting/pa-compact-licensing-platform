"""Email for privilege, payment, and qualifying license events.

Each event's ``aggregate_id`` is the ID of the row it is about: the privilege request for a
request event, the transaction for a payment event, the privilege for an issue, deactivation, or expiry event, and the
qualifying license for a license event.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, or_, select

from licensing_api.checkout import list_charged_fees
from licensing_api.context import ChangeContext
from licensing_api.days import compact_date_at, get_reference_time_zone
from licensing_api.events import handler
from licensing_api.notifications.recipients import (
    Recipient,
    get_commission_ops_recipients,
    get_practitioner_recipient_from_id,
    get_record_for_event,
    get_state_contact_recipients,
    get_state_name,
    queue_email_to_recipients,
)
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.privilege import AdministratorStatus, DeactivationReason, Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.reference import RefDenialReason
from licensing_api.repo.state_contact import ContactPurpose
from licensing_api.repo.transaction import Transaction

# The reasons recorded when a change to the qualifying license deactivates a privilege. A remote
# state whose privilege was deactivated this way is still told of the license change.
_LICENSE_STATUS_DEACTIVATION_REASONS = (
    DeactivationReason.QUALIFYING_LICENSE_INACTIVE,
    DeactivationReason.QUALIFYING_LICENSE_TERMINATED,
)


@handler('notifications.send_privilege_requested', EventType.PRIVILEGE_REQUESTED)
async def send_privilege_requested(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the remote state a paid request arrived. The PA's receipt covers the whole payment, so ``send_payment_receipt`` sends it."""
    request = await get_record_for_event(session, PrivilegeRequest, event)
    context = {'remote_state_name': await get_state_name(session, request.remote_state_code)}
    remote_state_contacts = await get_state_contact_recipients(
        session, request.remote_state_code, ContactPurpose.PRIVILEGES
    )
    await queue_email_to_recipients(
        session, ctx, event, 'privilege_requested_state', remote_state_contacts, context
    )


@handler('notifications.send_payment_receipt', EventType.PAYMENT_PAID)
async def send_payment_receipt(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Send the PA one receipt for a payment: each fee it charged, the total, and its reference."""
    transaction = await get_record_for_event(session, Transaction, event)
    pa = await get_practitioner_recipient_from_id(session, transaction.practitioner_id)
    # A payment event is recorded only once the transaction is paid, so paid_at is set.
    paid_at = cast(datetime, transaction.paid_at)
    fees = await list_charged_fees(session, [transaction])
    context = {
        'first_name': pa.first_name,
        'remote_state_names': list(dict.fromkeys(fee.remote_state_name for fee in fees)),
        'paid_on': compact_date_at(paid_at, await get_reference_time_zone(session)).isoformat(),
        'payment_reference': str(transaction.public_id),
        'fees': [
            {'description': fee.description, 'amount_cents': fee.amount_cents} for fee in fees
        ],
        'total_cents': transaction.amount_cents,
    }
    await queue_email_to_recipients(session, ctx, event, 'payment_paid', [pa.recipient], context)


@handler('notifications.send_privilege_issued', EventType.PRIVILEGE_ISSUED)
async def send_privilege_issued(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Give the PA their privilege number and expiry; tell the state of qualifying license and the Commission."""
    privilege = await get_record_for_event(session, Privilege, event)
    pa = await get_practitioner_recipient_from_id(session, privilege.practitioner_id)
    context = {'remote_state_name': await get_state_name(session, privilege.remote_state_code)}
    pa_context = context | {
        'first_name': pa.first_name,
        'privilege_number': privilege.privilege_number,
        'expires_on': privilege.expires_on.isoformat(),
    }
    await queue_email_to_recipients(
        session, ctx, event, 'privilege_issued', [pa.recipient], pa_context
    )
    staff = (
        await _get_qualifying_license_state_contacts(session, privilege.qualifying_license_id)
        + get_commission_ops_recipients()
    )
    await queue_email_to_recipients(session, ctx, event, 'privilege_issued_staff', staff, context)


@handler('notifications.send_privilege_denied', EventType.PRIVILEGE_DENIED)
async def send_privilege_denied(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA the remote state's denial and its reason; tell the state of qualifying license and the Commission."""
    request = await get_record_for_event(session, PrivilegeRequest, event)
    pa = await get_practitioner_recipient_from_id(session, request.practitioner_id)
    # A denied request always has a reason (chk_privilege_requests_denial_reason).
    reason = select(col(RefDenialReason.label)).where(
        col(RefDenialReason.code) == request.denial_reason_code
    )
    context = {'remote_state_name': await get_state_name(session, request.remote_state_code)}
    pa_context = context | {
        'first_name': pa.first_name,
        'denial_reason': (await session.scalars(reason)).one(),
    }
    await queue_email_to_recipients(
        session, ctx, event, 'privilege_denied', [pa.recipient], pa_context
    )
    staff = (
        await _get_qualifying_license_state_contacts(session, request.qualifying_license_id)
        + get_commission_ops_recipients()
    )
    await queue_email_to_recipients(session, ctx, event, 'privilege_denied_staff', staff, context)


@handler('notifications.send_privilege_deactivated', EventType.PRIVILEGE_DEACTIVATED)
async def send_privilege_deactivated(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA, with the deactivating state's note, and the remote state that issued the privilege.

    Nothing is sent for a privilege that ended because the PA's eligibility was withdrawn: the
    email about the withdrawal already tells them both.
    """
    privilege = await get_record_for_event(session, Privilege, event)
    if privilege.deactivation_reason == DeactivationReason.ELIGIBILITY_WITHDRAWN:
        return
    pa = await get_practitioner_recipient_from_id(session, privilege.practitioner_id)
    context = {
        'remote_state_name': await get_state_name(session, privilege.remote_state_code),
        'privilege_number': privilege.privilege_number,
    }
    pa_context = context | {'first_name': pa.first_name, 'note': privilege.deactivation_note}
    await queue_email_to_recipients(
        session, ctx, event, 'privilege_deactivated', [pa.recipient], pa_context
    )
    remote_state_contacts = await get_state_contact_recipients(
        session, privilege.remote_state_code, ContactPurpose.PRIVILEGES
    )
    await queue_email_to_recipients(
        session, ctx, event, 'privilege_deactivated_state', remote_state_contacts, context
    )


@handler(
    'notifications.send_privilege_expiry',
    EventType.PRIVILEGE_EXPIRING,
    EventType.PRIVILEGE_EXPIRED,
)
async def send_privilege_expiry(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Remind the PA a privilege expires soon, or tell them it has; each reminder is its own event."""
    privilege = await get_record_for_event(session, Privilege, event)
    pa = await get_practitioner_recipient_from_id(session, privilege.practitioner_id)
    context = {
        'first_name': pa.first_name,
        'remote_state_name': await get_state_name(session, privilege.remote_state_code),
        'privilege_number': privilege.privilege_number,
        'expires_on': privilege.expires_on.isoformat(),
    }
    expiring = event.type == EventType.PRIVILEGE_EXPIRING
    template = 'privilege_expiring' if expiring else 'privilege_expired'
    await queue_email_to_recipients(session, ctx, event, template, [pa.recipient], context)


@handler('notifications.send_license_status_changed', EventType.QUALIFYING_LICENSE_STATUS_CHANGED)
async def send_license_status_changed(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Tell the PA, and each remote state whose privilege rests on this license, its new status.

    A remote state is told if its privilege is active or was deactivated because of this
    license's status.
    """
    license = await get_record_for_event(session, QualifyingLicense, event)
    if license.practitioner_id is None:
        # A license the state reported before any PA claimed it: nobody to tell yet.
        return
    context = {
        'state_name': await get_state_name(session, license.state_code),
        'status': license.state_reported_status,
    }
    pa = await get_practitioner_recipient_from_id(session, license.practitioner_id)
    pa_context = context | {'first_name': pa.first_name}
    await queue_email_to_recipients(
        session, ctx, event, 'license_status_changed', [pa.recipient], pa_context
    )
    remote_states = select(col(Privilege.remote_state_code)).where(
        col(Privilege.qualifying_license_id) == license.id,
        or_(
            col(Privilege.administrator_status) == AdministratorStatus.ACTIVE,
            col(Privilege.deactivation_reason).in_(_LICENSE_STATUS_DEACTIVATION_REASONS),
        ),
    )
    remote_state_contacts = await get_state_contact_recipients(
        session, set((await session.scalars(remote_states)).all()), ContactPurpose.PRIVILEGES
    )
    await queue_email_to_recipients(
        session, ctx, event, 'license_status_changed_state', remote_state_contacts, context
    )


async def _get_qualifying_license_state_contacts(
    session: AsyncSession, qualifying_license_id: int
) -> list[Recipient]:
    """Return the addresses that take application notifications for the state that issued this qualifying license."""
    statement = select(col(QualifyingLicense.state_code)).where(
        col(QualifyingLicense.id) == qualifying_license_id
    )
    licensing_state_code = (await session.scalars(statement)).one()
    return await get_state_contact_recipients(
        session, licensing_state_code, ContactPurpose.APPLICATIONS
    )


PRIVILEGE_HANDLERS = (
    send_privilege_requested,
    send_payment_receipt,
    send_privilege_issued,
    send_privilege_denied,
    send_privilege_deactivated,
    send_privilege_expiry,
    send_license_status_changed,
)
