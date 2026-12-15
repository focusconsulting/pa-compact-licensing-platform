"""Event handlers that ask NCCPA about a PA when the PA sends an application to a state.

The Worker runs them, so a PA submitting and staff opening an application never wait on
NCCPA. The state reviewing the application sees the answer beside what the PA entered
(engineering/docs/eligibility-review.md).
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext
from licensing_api.events import Handler, handler
from licensing_api.nccpa import NccpaCertificationStatusResponse, NccpaClient, NccpaError
from licensing_api.notifications.recipients import get_record_for_event
from licensing_api.repo.credential_lookup import (
    LookupOutcome,
    LookupProvider,
    find_lookup_for_event,
    record_lookup,
)
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner

logger = logging.getLogger(__name__)


def credential_check_handlers(nccpa: NccpaClient) -> tuple[Handler, ...]:
    """Build the handlers that look a PA up, which call NCCPA through ``nccpa``."""

    @handler(
        'credential_checks.look_up_nccpa_certification',
        EventType.APPLICATION_SUBMITTED,
        EventType.APPLICATION_RESUBMITTED,
    )
    async def look_up_nccpa_certification(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        """Ask NCCPA for the PA's certification and store the answer for the state reviewing the application.

        A PA who gave no certification number is not looked up. An event that already has an
        answer is not asked about again, because the Worker may run a handler twice for one event.
        """
        application = await get_record_for_event(session, ParticipationApplication, event)
        practitioner = await session.get_one(Practitioner, application.practitioner_id)
        number = practitioner.nccpa_certification_number
        if not number or await find_lookup_for_event(session, event.event_id, LookupProvider.NCCPA):
            return
        outcome, certification = await _ask_nccpa_for_certification(nccpa, number)
        await record_lookup(
            session,
            ctx,
            application,
            event,
            LookupProvider.NCCPA,
            outcome,
            result=_pick_certification_fields_to_show(certification) if certification else None,
            raw_response=(
                certification.model_dump(mode='json', by_alias=True) if certification else None
            ),
        )

    return (look_up_nccpa_certification,)


async def _ask_nccpa_for_certification(
    nccpa: NccpaClient, certification_number: str
) -> tuple[LookupOutcome, NccpaCertificationStatusResponse | None]:
    """Return how the lookup ended, and NCCPA's answer when it found the PA.

    A failure is returned, not raised. A lookup never holds up the state's decision, and a
    raised error would make the Worker ask again several times for an answer the state can
    see is missing.
    """
    try:
        certification = await nccpa.get_certification_status(int(certification_number))
    except ValueError:
        # The PA typed something that is not an NCCPA ID, so NCCPA has no such PA.
        return LookupOutcome.NO_MATCH, None
    except NccpaError as error:
        logger.warning('NCCPA lookup failed', extra={'error': str(error)})
        return LookupOutcome.FAILED, None
    if certification is None:
        return LookupOutcome.NO_MATCH, None
    return LookupOutcome.FOUND, certification


def _pick_certification_fields_to_show(
    certification: NccpaCertificationStatusResponse,
) -> dict[str, Any]:
    """Return the fields of NCCPA's answer the reviewing state is shown, with each date as ``YYYY-MM-DD`` or None."""
    certified_on, expires_on = certification.certification_date, certification.expiration_date
    return {
        'certification_status': certification.certification_status,
        'certification_date': certified_on.date().isoformat() if certified_on else None,
        'expiration_date': expires_on.date().isoformat() if expires_on else None,
        'first_name': certification.first_name,
        'last_name': certification.last_name,
    }
