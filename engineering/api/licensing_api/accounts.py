"""The Worker's side of staff accounts: the Cognito calls a staff change needs.

The API records a staff member and emits an event; these handlers then act in Cognito. A
deactivated user is skipped: they keep their Cognito account, and the API refuses their requests.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext
from licensing_api.events import Handler, handler
from licensing_api.identity import IdentityProvider
from licensing_api.notifications.recipients import aggregate
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.user import User


def account_handlers(identity: IdentityProvider) -> tuple[Handler, ...]:
    """The handlers that act in the user pool ``identity`` reaches."""

    @handler('accounts.invite', EventType.USER_INVITED)
    async def invite(session: AsyncSession, ctx: ChangeContext, event: DomainEvent) -> None:
        """Create the staff member in Cognito, which emails them a temporary password."""
        user = await aggregate(session, User, event)
        if user.is_active:
            await identity.invite(user.email)

    @handler('accounts.remove_authenticator', EventType.USER_MFA_RESET)
    async def remove_authenticator(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        """Remove the user's authenticator app, so they add a new one at their next sign-in."""
        user = await aggregate(session, User, event)
        if user.is_active:
            await identity.remove_authenticator(user.email)

    return (invite, remove_authenticator)
