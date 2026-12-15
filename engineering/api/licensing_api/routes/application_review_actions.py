"""Routes for a state's staff to act on an application they are reviewing.

The routes that read the applications are in ``application_review.py``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode
from licensing_api.permissions import Permission, require
from licensing_api.repo.application_transition import (
    InvalidTransitionError,
    move_application_to_status,
)
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.participation_application import ApplicationStatus
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.application_review import (
    NOT_FOUND_RESPONSE,
    ApplicationId,
    ApplicationRowOut,
    build_application_rows,
    find_application_in_state,
)

states = APIRouter(prefix='/applications')


class InformationRequestCreate(BaseModel):
    """What the state asks the PA to send or explain. The PA reads it on their application."""

    model_config = ConfigDict(
        extra='forbid', json_schema_extra=example(note='Please send your transcript.')
    )

    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


@states.post(
    '/{application_id}/information-requests',
    status_code=201,
    name='Ask a PA for more information',
    description=(
        'Sends the application back to the PA with a note saying what the state needs '
        '(Rule 3 §3.4(a)(6)). The PA is emailed a link, never the note itself, and answers by '
        'resubmitting. The state may ask as many times as it needs, but only while it has '
        'the application: one that is waiting on the PA, decided, or withdrawn is '
        '`409 INVALID_TRANSITION`.'
    ),
    responses=NOT_FOUND_RESPONSE,
)
async def request_information(
    state_code: StateCodeInPath,
    application_id: ApplicationId,
    body: InformationRequestCreate,
    _caller: Annotated[User, require(Permission.WRITE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[ApplicationRowOut]:
    """Record the state's request and return the application as the state's list now shows it.

    The response is the list's row, not the whole application, because the caller needs
    ``write`` only and the whole application shows fields that need ``read_private``.
    """
    application = await find_application_in_state(
        session, state_code, application_id, for_update=True
    )
    try:
        await move_application_to_status(
            session,
            ctx,
            application,
            ApplicationStatus.INFO_REQUESTED,
            EventType.APPLICATION_INFO_REQUESTED,
            request_note=body.note,
        )
    except InvalidTransitionError as error:
        raise AppError(409, ErrorCode.InvalidTransition, [str(error)]) from error
    await session.commit()
    return Data(data=(await build_application_rows(session, [application]))[0])
