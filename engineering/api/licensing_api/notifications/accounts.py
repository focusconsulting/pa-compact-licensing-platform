"""Email about a PA's account: the code that confirms a new email address.

Each event's ``aggregate_id`` is the ID of the email change request it is about.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api import email_change
from licensing_api.context import ChangeContext
from licensing_api.events import handler
from licensing_api.notifications.recipients import (
    Recipient,
    get_practitioner_recipient_from_id,
    get_record_for_event,
    queue_email_to_recipients,
)
from licensing_api.repo import user as users
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.practitioner import Practitioner


@handler('notifications.send_email_change_code', EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED)
async def send_email_change_code(
    session: AsyncSession, ctx: ChangeContext, event: DomainEvent
) -> None:
    """Email the code to the new address, and tell the PA's current address a change was asked for.

    The code is made here, not in the request, so that only its hash is kept on the request. A
    request that already has a code, or is no longer open, gets nothing. When another account
    already has the new address, the request is cancelled and that address is told so instead,
    without the PA's name.
    """
    request = await get_record_for_event(session, EmailChangeRequest, event)
    if not request.is_open or request.code_hash is not None:
        return
    new_address = [Recipient(request.new_email)]
    if await users.email_taken(session, request.new_email):
        request.cancelled_at = utc_now()
        request.updated_by = ctx.user_id
        await queue_email_to_recipients(
            session, ctx, event, 'email_change_address_in_use', new_address, {'first_name': None}
        )
        return
    code = email_change.generate_code()
    request.code_hash = email_change.hash_code(code, request.public_id)
    request.code_expires_at = utc_now() + email_change.CODE_LIFETIME
    request.updated_by = ctx.user_id
    practitioner_id = (
        await session.scalars(
            select(col(Practitioner.id)).where(col(Practitioner.user_id) == request.user_id)
        )
    ).one()
    pa = await get_practitioner_recipient_from_id(session, practitioner_id)
    await queue_email_to_recipients(
        session,
        ctx,
        event,
        'email_change_code',
        new_address,
        {'first_name': pa.first_name, 'code': code},
    )
    await queue_email_to_recipients(
        session,
        ctx,
        event,
        'email_change_requested_notice',
        [pa.recipient],
        {'first_name': pa.first_name},
    )


ACCOUNT_EMAIL_HANDLERS = (send_email_change_code,)
