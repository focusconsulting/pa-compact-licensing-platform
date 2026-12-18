"""Event handlers that create and update sign-in accounts in Cognito.

The API records a staff member, an authenticator reset for anyone, or a PA's new email in the
database and emits an event. The Worker then runs these handlers, which make the matching change
in Cognito. A deactivated user is skipped: they keep their Cognito account, and the API refuses
their requests.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext
from licensing_api.events import Handler, handler
from licensing_api.identity import IdentityProvider
from licensing_api.notifications.recipients import get_record_for_event
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.email_change import EmailChangeRequest
from licensing_api.repo.user import Role, User


def account_handlers(
    staff_identity: IdentityProvider, pa_identity: IdentityProvider
) -> tuple[Handler, ...]:
    """Build the account handlers, which make their changes in the staff user pool or the PA user pool.

    Only staff are invited; PAs create their own accounts.
    """

    @handler('accounts.invite', EventType.USER_INVITED)
    async def invite_staff_user(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        """Create the staff member in Cognito, which emails them a temporary password."""
        user = await get_record_for_event(session, User, event)
        if user.is_active:
            await staff_identity.invite_user(user.email)

    @handler('accounts.remove_authenticator', EventType.USER_MFA_RESET)
    async def remove_authenticator(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        """Remove the user's authenticator app, so they add a new one at their next sign-in."""
        user = await get_record_for_event(session, User, event)
        if user.is_active:
            identity = pa_identity if user.role == Role.LICENSEE else staff_identity
            await identity.remove_authenticator(user.email)

    @handler('accounts.change_email', EventType.PRACTITIONER_EMAIL_CHANGED)
    async def change_email(session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
        """Change the PA's sign-in email in Cognito to the address they confirmed."""
        request = await get_record_for_event(session, EmailChangeRequest, event)
        user = await session.get_one(User, request.user_id)
        await pa_identity.change_email(
            request.previous_email, request.new_email, account_id=str(user.public_id)
        )

    return (invite_staff_user, remove_authenticator, change_email)
