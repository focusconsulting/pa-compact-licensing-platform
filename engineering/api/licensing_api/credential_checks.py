"""Event handlers that ask NCCPA and FSMB about a PA when the PA sends an application to a state.

The Worker runs them, so a PA submitting and staff opening an application never wait on
either. The state reviewing the application sees the answers beside what the PA entered
(engineering/docs/eligibility-review.md).
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from licensing_api.context import ChangeContext
from licensing_api.events import Handler, handler
from licensing_api.fsmb import (
    REPORT_NOT_READY,
    FsmbClient,
    FsmbError,
    FsmbReport,
    get_fid_of_single_match,
)
from licensing_api.nccpa import NccpaCertificationStatusResponse, NccpaClient, NccpaError
from licensing_api.notifications.recipients import get_record_for_event
from licensing_api.repo.credential_lookup import (
    LookupOutcome,
    LookupProvider,
    find_lookup_for_event,
    record_credential_lookup,
)
from licensing_api.repo.domain_event import DomainEvent, EventType
from licensing_api.repo.history import set_fields_with_history
from licensing_api.repo.participation_application import ParticipationApplication
from licensing_api.repo.practitioner import Practitioner

logger = logging.getLogger(__name__)


# The events that mean a PA sent an application to a state, for the first time or again.
_SUBMISSION_EVENTS = (EventType.APPLICATION_SUBMITTED, EventType.APPLICATION_RESUBMITTED)


def build_credential_check_handlers(nccpa: NccpaClient, fsmb: FsmbClient) -> tuple[Handler, ...]:
    """Build the handlers that look a PA up, which call NCCPA through ``nccpa`` and FSMB through ``fsmb``."""

    @handler('credential_checks.look_up_nccpa_certification', *_SUBMISSION_EVENTS)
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
        await record_credential_lookup(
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

    @handler('credential_checks.look_up_fsmb_licenses', *_SUBMISSION_EVENTS)
    async def look_up_fsmb_licenses(
        session: AsyncSession, ctx: ChangeContext, event: DomainEvent
    ) -> None:
        """Ask FSMB for the licenses boards have reported for the PA and store the answer for the state reviewing the application.

        An event that already has an answer is not asked about again, because the Worker may
        run a handler twice for one event.
        """
        if await find_lookup_for_event(session, event.event_id, LookupProvider.FSMB):
            return
        application = await get_record_for_event(session, ParticipationApplication, event)
        practitioner = await session.get_one(Practitioner, application.practitioner_id)
        outcome, report = await _ask_fsmb_for_report(session, ctx, fsmb, practitioner)
        await record_credential_lookup(
            session,
            ctx,
            application,
            event,
            LookupProvider.FSMB,
            outcome,
            result=_pick_license_fields_to_show(report) if report else None,
            raw_response=report.model_dump(mode='json', by_alias=True) if report else None,
        )

    return (look_up_nccpa_certification, look_up_fsmb_licenses)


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
    return {
        'certification_status': certification.certification_status,
        'certification_date': _to_iso_date(certification.certification_date),
        'expiration_date': _to_iso_date(certification.expiration_date),
        'first_name': certification.first_name,
        'last_name': certification.last_name,
    }


async def _ask_fsmb_for_report(
    session: AsyncSession, ctx: ChangeContext, fsmb: FsmbClient, practitioner: Practitioner
) -> tuple[LookupOutcome, FsmbReport | None]:
    """Return how the lookup ended, and FSMB's report on the PA when it has one.

    A failure is returned, not raised, for the reason ``_ask_nccpa_for_certification`` gives.
    """
    try:
        fsmb_id, search_outcome = await _find_fsmb_id(session, ctx, fsmb, practitioner)
        if fsmb_id is None:
            return search_outcome, None
        report = await fsmb.get_current_report(fsmb_id)
    except FsmbError as error:
        logger.warning('FSMB lookup failed', extra={'error': str(error)})
        return LookupOutcome.FAILED, None
    if report is None or report is REPORT_NOT_READY:
        return LookupOutcome.NO_REPORT, None
    return LookupOutcome.FOUND, report


async def _find_fsmb_id(
    session: AsyncSession, ctx: ChangeContext, fsmb: FsmbClient, practitioner: Practitioner
) -> tuple[str | None, LookupOutcome]:
    """Return the ID FSMB gives the PA, and how the search for it ended.

    The ID is None unless the outcome is ``FOUND``: FSMB has no such person, or has several.

    The first time, FSMB is searched by the PA's legal name and date of birth, and the ID is
    saved on the PA so later lookups skip the search. An ID is taken only from a search that
    finds one person: FSMB does not rank its matches, and a wrong ID would show the state
    another person's licenses.
    """
    if practitioner.fsmb_fid:
        return practitioner.fsmb_fid, LookupOutcome.FOUND
    legal_name = ' '.join(
        part
        for part in (
            practitioner.legal_first_name,
            practitioner.legal_middle_name,
            practitioner.legal_last_name,
        )
        if part
    )
    try:
        matches = await fsmb.search_physicians(
            name=legal_name, birth_date=practitioner.date_of_birth
        )
    except ValueError:
        # The PA's name or date of birth is missing or is not one FSMB accepts, so FSMB cannot find them.
        return None, LookupOutcome.NO_MATCH
    fsmb_id = get_fid_of_single_match(matches)
    if fsmb_id is None:
        several = matches.metadata.total_items > 1
        return None, LookupOutcome.SEVERAL_MATCHES if several else LookupOutcome.NO_MATCH
    await set_fields_with_history(session, ctx, practitioner, {'fsmb_fid': fsmb_id})
    return fsmb_id, LookupOutcome.FOUND


def _pick_license_fields_to_show(report: FsmbReport) -> dict[str, Any]:
    """Return the licenses in FSMB's report, and when the report was made, each date as ``YYYY-MM-DD`` or None.

    The report's board orders and DEA registrations are left out.
    """
    as_of = report.as_of_date_time_utc
    return {
        'as_of': as_of.isoformat() if as_of else None,
        'licenses': [
            {
                'issuer_name': license.issuer_name,
                'license_type': license.license_type,
                'status': license.status,
                'license_number': license.license_number,
                'issue_date': _to_iso_date(license.issue_date),
                'expiration_date': _to_iso_date(license.expiration_date),
                'report_date': _to_iso_date(license.report_date),
            }
            for license in report.licenses or []
        ],
    }


def _to_iso_date(instant: datetime | None) -> str | None:
    """Return the day of ``instant`` as ``YYYY-MM-DD``, or None for a date the provider did not give."""
    return instant.date().isoformat() if instant else None
