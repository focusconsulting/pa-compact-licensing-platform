"""Routes for a PA to change their email address, confirmed with a code sent to the new address.

The PA's email is both where the Commission and states write to them and what they sign in
with, so confirming changes both. The Worker emails the code and tells the old address that a
change was asked for. Confirming changes the sign-in account in Cognito before anything is
saved, so an address Cognito refuses leaves the PA's email as it was.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api import email_change
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session, get_pa_identity
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.identity import EmailInUseError, IdentityProvider
from licensing_api.permissions import Permission, require
from licensing_api.practitioners import get_own_practitioner
from licensing_api.repo import history
from licensing_api.repo import user as users
from licensing_api.repo.audit_log import write_audit_entry
from licensing_api.repo.base import utc_now
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.email_change import (
    EmailChangeRequest,
    count_requests_since,
    lock_open_request,
)
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.profile import ProfileOut, build_profile_response

me = APIRouter(prefix='/email-change')

# Lowercased, as every account's email is, so one address cannot belong to two accounts.
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=254, pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$'
    ),
]
_NEW_EMAIL = 'jordan.new@example.com'


class EmailChangeIn(BaseModel):
    """The address the PA wants to use from now on."""

    model_config = ConfigDict(extra='forbid', json_schema_extra=example(email=_NEW_EMAIL))

    email: Email


class EmailChangeOut(BaseModel):
    """The request waiting for its code."""

    model_config = ConfigDict(
        json_schema_extra=example(new_email=_NEW_EMAIL, requested_at='2026-12-16T15:00:00Z')
    )

    new_email: str
    requested_at: datetime


class EmailChangeConfirmation(BaseModel):
    """The six-digit code emailed to the new address."""

    model_config = ConfigDict(extra='forbid', json_schema_extra=example(code='042917'))

    code: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r'^\d{6}$')]


_REQUEST_ERRORS: dict[int | str, dict[str, Any]] = {
    429: {'model': ErrorResponse, 'description': '`RATE_LIMITED`: five requests in the last hour'}
}
_CONFIRM_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No request is waiting for a code'},
    409: {'model': ErrorResponse, 'description': '`USER_EXISTS`: another account has the address'},
}


@me.post(
    '',
    status_code=202,
    name='Ask to change my email',
    description=(
        'Emails a code to the new address, good for 15 minutes, and tells your current address '
        'that a change was asked for. A new request replaces one still waiting. The answer is '
        'the same whether or not another account has the address. `429 RATE_LIMITED` after five '
        'requests in an hour.'
    ),
    responses=_REQUEST_ERRORS,
)
async def request_email_change(
    body: EmailChangeIn,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[EmailChangeOut]:
    """Record the request and emit ``practitioner.email_change_requested``, whose handler sends the code."""
    # Locking the practitioner first makes two requests from one PA wait for each other, so the
    # second finds and cancels the first instead of also adding an open request.
    practitioner = await get_own_practitioner(session, caller, for_update=True)
    if body.email == caller.email and practitioner.correspondence_email in (None, body.email):
        raise AppError(422, ErrorCode.ValidationError, ['This is already your email'])
    an_hour_ago = utc_now() - timedelta(hours=1)
    if await count_requests_since(session, caller.id, an_hour_ago) >= (
        email_change.MAX_REQUESTS_PER_HOUR
    ):
        raise AppError(429, ErrorCode.RateLimited, ['Try again in an hour'])
    replaced = await lock_open_request(session, caller.id)
    if replaced is not None:
        replaced.cancelled_at = utc_now()
        replaced.updated_by = ctx.user_id
    request = EmailChangeRequest(
        user_id=caller.id,
        new_email=body.email,
        created_by=ctx.user_id,
    )
    session.add(request)
    await emit_event(session, ctx, EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED, request)
    await session.commit()
    return Data(data=EmailChangeOut(new_email=request.new_email, requested_at=request.created_at))


@me.post(
    '/confirm',
    name='Confirm my new email',
    description=(
        'Changes your email to the new address: where we write to you, and what you sign in '
        'with. `422 CODE_INVALID` for a code that is wrong or has expired; the fifth wrong code '
        'cancels the request, and you ask again.'
    ),
    responses=_CONFIRM_ERRORS,
)
async def confirm_email_change(
    body: EmailChangeConfirmation,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    pa_identity: Annotated[IdentityProvider, Depends(get_pa_identity)],
) -> Data[ProfileOut]:
    """Check the code, then change the email on the practitioner record and, when it differs, the user.

    Writes the practitioner's history and emits ``practitioner.profile_changed``. A new sign-in
    email is changed in Cognito first, then gets an audit entry and ``practitioner.email_changed``.
    If the commit fails after Cognito has changed, the PA signs in with the new email, is found
    by their account ID, and confirming again completes the change.
    """
    # Locked in the same order as a new request locks them, so the two cannot deadlock.
    practitioner = await get_own_practitioner(session, caller, for_update=True)
    request = await lock_open_request(session, caller.id)
    if request is None:
        raise AppError(404, ErrorCode.NotFound, ['Ask for a new code'])
    if not _code_is_current_and_matches(request, body.code):
        await _record_failed_attempt(session, ctx, request)
        raise AppError(422, ErrorCode.CodeInvalid, ['The code is wrong or has expired'])
    if await users.email_taken(session, request.new_email, except_user_id=caller.id):
        raise AppError(409, ErrorCode.UserExists, ['Another account uses this email'])
    if request.new_email != caller.email:
        try:
            await pa_identity.change_email(str(caller.public_id), request.new_email)
        except EmailInUseError as error:
            raise AppError(
                409, ErrorCode.UserExists, ['Another account uses this email']
            ) from error
    before = history.snapshot_entity(practitioner)
    practitioner.correspondence_email = request.new_email
    practitioner.contact_entered_by = ctx.user_id
    practitioner.updated_by = ctx.user_id
    await history.write_history(session, ctx, practitioner, before=before)
    request.confirmed_at = utc_now()
    request.updated_by = ctx.user_id
    await emit_event(session, ctx, EventType.PRACTITIONER_PROFILE_CHANGED, practitioner)
    if request.new_email != caller.email:
        await _change_sign_in_email(session, ctx, caller, request)
    await session.commit()
    return Data(data=await build_profile_response(session, caller, practitioner))


async def _change_sign_in_email(
    session: AsyncSession, ctx: ChangeContext, caller: User, request: EmailChangeRequest
) -> None:
    """Record the caller's new sign-in email, which Cognito already has, audit it, and emit ``practitioner.email_changed``."""
    await write_audit_entry(
        session,
        ctx,
        'user.email_changed',
        caller,
        before={'email': caller.email},
        after={'email': request.new_email},
    )
    caller.email = request.new_email
    caller.updated_by = ctx.user_id
    await emit_event(session, ctx, EventType.PRACTITIONER_EMAIL_CHANGED, request)


def _code_is_current_and_matches(request: EmailChangeRequest, code: str) -> bool:
    """Whether a code has been sent for the request, is less than 15 minutes old, and is ``code``."""
    if request.code_hash is None or request.code_expires_at is None:
        return False
    if utc_now() >= request.code_expires_at:
        return False
    return email_change.code_matches(code, request.public_id, request.code_hash)


async def _record_failed_attempt(
    session: AsyncSession, ctx: ChangeContext, request: EmailChangeRequest
) -> None:
    """Count a wrong or expired code, cancel the request at the fifth, and commit before the route refuses the code."""
    request.failed_attempts += 1
    if request.failed_attempts >= email_change.MAX_FAILED_ATTEMPTS:
        request.cancelled_at = utc_now()
    request.updated_by = ctx.user_id
    await session.commit()
