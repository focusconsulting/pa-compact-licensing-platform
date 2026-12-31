"""Email about a PA's account: the code that confirms a new email address.

Each event's ``aggregate_id`` is the ID of the email change request it is about.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api import email_change
from licensing_api.context import ChangeContext
from licensing_api.events import Handler, handler
from licensing_api.identity import IdentityProvider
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
from licensing_api.repo.user import User


def build_account_email_handlers(pa_identity: IdentityProvider) -> tuple[Handler, ...]:
    """Build the account email handlers, which look up addresses in the PA user pool, ``pa_identity``."""

    @handler('notifications.send_email_change_code', EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED)
    async def send_email_change_code(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        """Email the code to the new address, and tell the PA's current address a change was asked for.

        The code is made here, not in the request, so that only its hash is kept on the
        request. A request that already has a code, or is no longer open, gets nothing. When
        another account already has the new address, that address is told so instead, without
        the PA's name. The request stays open with no code, so every code the PA enters is
        refused as wrong, as it is for a free address, and the PA cannot learn whether the
        address has an account.
        """
        request = await get_record_for_event(session, EmailChangeRequest, event)
        if not request.is_open or request.code_hash is not None:
            return
        new_address = [Recipient(request.new_email)]
        if await _another_account_has_new_email(session, pa_identity, request):
            await queue_email_to_recipients(
                session,
                ctx,
                event,
                'email_change_address_in_use',
                new_address,
                {'first_name': None},
            )
            return
        code = email_change.generate_confirmation_code()
        request.code_hash = email_change.hash_confirmation_code(code, request.public_id)
        request.code_expires_at = utc_now() + email_change.CONFIRMATION_CODE_LIFETIME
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

    return (send_email_change_code,)


async def _another_account_has_new_email(
    session: AsyncSession, pa_identity: IdentityProvider, request: EmailChangeRequest
) -> bool:
    """Return whether another user has the request's new email, in the database or confirmed in the PA user pool.

    The user pool is asked as well because a PA's user row is made at their first sign-in, so a
    PA who has registered but never signed in has an account there and no row yet. An account
    that never confirmed the address does not count: it is deleted when the PA confirms it.
    """
    if await users.is_email_taken(session, request.new_email, except_user_id=request.user_id):
        return True
    account = await pa_identity.find_account(request.new_email)
    if account is None or not account.email_confirmed:
        return False
    pa_user = await session.get_one(User, request.user_id)
    return account.id != str(pa_user.public_id)
