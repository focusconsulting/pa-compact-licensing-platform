"""Routes for a state's staff to review the applications naming it as the state of qualifying license.

Reading one application shows the PA's private fields, so it needs ``read_private`` and is
written to the audit log.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, func, select

from licensing_api.consts import StateCodeInPath
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.days import (
    compact_date_at,
    days_between,
    get_compact_today,
    get_reference_time_zone,
)
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.information_request import (
    get_latest_information_request,
    get_resubmit_by_date,
    is_past_resubmit_by_date,
)
from licensing_api.nccpa import CertificationStatus
from licensing_api.permissions import Permission, get_held_permissions, require
from licensing_api.repo import audit_log
from licensing_api.repo.application_review import (
    InformationRequest,
    find_earlier_denial,
    find_license_on_record,
    is_received_by_state,
    list_information_requests,
)
from licensing_api.repo.attestation import Attestation, ParticipationApplicationAttestation
from licensing_api.repo.credential_lookup import (
    LookupOutcome,
    LookupProvider,
    find_latest_lookup,
    pick_licenses_issued_by_state,
)
from licensing_api.repo.eligibility_decision import (
    PROFILE_FIELD_GROUPS,
    ProfileFieldGroup,
    list_eligibility_denial_reasons,
)
from licensing_api.repo.pagination import paginate
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
    get_application_id,
    get_received_at,
)
from licensing_api.repo.practitioner import Practitioner, PractitionerOtherName, join_name_parts
from licensing_api.repo.practitioner_record import (
    ProfileDetail,
    find_changes_since_verification,
    get_names_of_users,
)
from licensing_api.repo.qualifying_license import (
    LicenseSource,
    QualifyingLicense,
    normalize_license_number,
)
from licensing_api.repo.state import State
from licensing_api.repo.status import LicenseComputedStatus, get_qualifying_license_status
from licensing_api.repo.user import User
from licensing_api.responses import Data, Paged, PageQuery, example, page_query
from licensing_api.routes.document import DocumentOut

states = APIRouter(prefix='/applications')

Session = Annotated[AsyncSession, Depends(get_db_session)]
ApplicationId = Annotated[UUID, Path(description="The application's ID")]
NOT_FOUND_RESPONSE: dict[int | str, dict[str, Any]] = {
    404: {'model': ErrorResponse, 'description': 'No such application in this state'}
}

_UNDECIDED_STATUSES = (ApplicationStatus.SUBMITTED, ApplicationStatus.INFO_REQUESTED)
_DECIDED_STATUSES = (
    ApplicationStatus.ELIGIBLE,
    ApplicationStatus.DENIED,
    ApplicationStatus.ELIGIBILITY_WITHDRAWN,
    ApplicationStatus.SUPERSEDED,
    ApplicationStatus.WITHDRAWN,
)
PERSONAL_INFORMATION_EXAMPLE: dict[str, Any] = {
    'legal_name': 'Jordan Alex Sample',
    'date_of_birth': '1988-03-14',
    'correspondence_email': 'jordan@sample-pa.example',
    'phone': '7855550100',
    'residence_line1': '100 Sample Street',
    'residence_line2': None,
    'residence_city': 'Sample City',
    'residence_region': 'KS',
    'residence_postal_code': '66002',
    'other_names': [],
    'npi': '1234567893',
    'nccpa_certification_number': '1234567',
    'nccpa_certification_status': 'Certified',
    'nccpa_certification_expires_on': '2027-12-31',
    'pa_program_name': 'Sample University PA program',
    'pa_program_graduation_year': 2015,
    'verified': {
        'identity': {
            'state_code': 'KS',
            'verified_at': '2026-10-20T16:00:00Z',
            'entered_by': 'Jordan Sample',
            'changed_at': {},
        }
    },
}
_EXAMPLE_ROW: dict[str, Any] = {
    'id': '3d7e2a91-6b0c-4f58-a2e4-9c1b8f0d5e36',
    'practitioner_id': '5f2c8e1a-7b3d-4c9e-8a1f-2d6b4e9c0a37',
    'name': 'Jordan Sample',
    'status': ApplicationStatus.SUBMITTED,
    'opened_at': '2026-10-14T15:04:05Z',
    'age_days': 6,
    'requested_at': None,
    'resubmit_by': None,
    'days_left': None,
    'is_incomplete': False,
    'decided_at': None,
    'withdrawn_at': None,
}

_EXAMPLE_CASE: dict[str, Any] = {
    **_EXAMPLE_ROW,
    'license': {
        'claimed_number': 'PA-000123',
        'claimed_expires_on': '2027-06-30',
        'on_record': {
            'license_number': 'PA-000123',
            'expires_on': '2027-06-30',
            'issued_on': '2021-07-01',
            'status': 'active',
            'is_unrestricted': True,
            'source': 'manual',
            'as_of': '2026-10-12T09:00:00Z',
        },
        'number_matches': True,
        'expiry_matches': True,
        'on_record_belongs_to_another_pa': False,
        'fsmb': {
            'outcome': 'found',
            'fetched_at': '2026-10-14T15:04:09Z',
            'as_of': '2026-10-01T12:00:00Z',
            'licenses': [
                {
                    'license_number': 'PA-000123',
                    'license_type': 'Full',
                    'status': 'Active',
                    'issued_on': '2021-07-01',
                    'expires_on': '2027-06-30',
                    'reported_on': '2026-09-15',
                    'number_matches': True,
                    'expiry_matches': True,
                }
            ],
        },
    },
    'personal': PERSONAL_INFORMATION_EXAMPLE,
    'statements': [
        {
            'code': 'truthfulness',
            'text': 'I attest that the information in this application is true and accurate.',
            'accepted_at': '2026-10-14T15:04:05Z',
        }
    ],
    'certification': {
        'outcome': 'found',
        'fetched_at': '2026-10-14T15:04:09Z',
        'status': 'Certified',
        'certified_on': '2015-09-01',
        'expires_on': '2027-12-31',
        'last_name_differs': False,
    },
    'sworn_name': 'Jordan Alex Sample',
    'sworn_at': '2026-10-14T15:04:05Z',
    'information_requests': [],
    'earlier_denial': None,
    'answer_by_if_asked': '2026-12-13',
    'may_review': True,
    'may_withdraw': False,
    'may_find_eligible': True,
    'denial_reasons': [
        {'code': 'nccpa_not_current', 'label': 'Does not hold current NCCPA certification'}
    ],
}


class ApplicationRowOut(BaseModel):
    """One application in a state's list.

    ``age_days`` counts from the day the state received it. While the application waits on the
    PA, ``requested_at`` is when the state asked, ``resubmit_by`` the last day it must have the
    answer (Rule 3 §3.7(a)(1)), and ``days_left`` the days until then, which stops at 0; all
    three are null otherwise. ``is_incomplete`` is true once that last day has ended without an
    answer. ``withdrawn_at`` is when the PA or the state withdrew the application.
    """

    model_config = ConfigDict(json_schema_extra=example(**_EXAMPLE_ROW))

    id: UUID
    practitioner_id: UUID
    name: str
    status: ApplicationStatus
    opened_at: datetime
    age_days: int
    requested_at: datetime | None
    resubmit_by: date | None
    days_left: int | None
    is_incomplete: bool
    decided_at: datetime | None
    withdrawn_at: datetime | None


class LicenseOnRecordOut(BaseModel):
    """The state's own record of a license. ``as_of`` is when the record was last written."""

    license_number: str
    expires_on: date | None
    issued_on: date | None
    status: LicenseComputedStatus
    is_unrestricted: bool
    source: LicenseSource
    as_of: datetime


class FsmbLicenseOut(BaseModel):
    """A license this state's board reported to FSMB for the PA, compared with the one the PA gave.

    ``status`` and ``license_type`` are the board's own words. ``reported_on`` is the day the
    board last reported the license.
    """

    license_number: str | None
    license_type: str | None
    status: str | None
    issued_on: date | None
    expires_on: date | None
    reported_on: date | None
    number_matches: bool
    expiry_matches: bool


class FsmbLookupOut(BaseModel):
    """What FSMB last answered about the PA.

    ``outcome`` is ``found``; ``no_match`` when FSMB has no such person; ``several_matches``
    when its search found more than one person, so none was taken; ``no_report`` when FSMB
    has no report to give on the PA; or ``failed`` when FSMB could not be asked. ``as_of`` is
    when FSMB made the report. ``licenses`` holds only the licenses issued by this state, and
    is empty unless the outcome is ``found``.
    """

    outcome: LookupOutcome
    fetched_at: datetime
    as_of: datetime | None
    licenses: list[FsmbLicenseOut]


class LicenseComparisonOut(BaseModel):
    """The license the PA gave beside the state's record of it and FSMB's.

    ``on_record`` is null when the state has no license with that number.
    ``on_record_belongs_to_another_pa`` is true when the state's license with that number is
    already linked to a different PA. Such a license matches on neither the number nor the date.
    ``fsmb`` is null until FSMB has been asked, which happens shortly after the PA submits.
    """

    claimed_number: str | None
    claimed_expires_on: date | None
    on_record: LicenseOnRecordOut | None
    number_matches: bool
    expiry_matches: bool
    on_record_belongs_to_another_pa: bool
    fsmb: FsmbLookupOut | None


class GroupVerification(BaseModel):
    """The state that verified a group of the PA's fields, when, and who last entered them.

    ``entered_by`` is the PA's legal name or a state staff member's name. It is null when the
    system entered the fields, such as when loading a state's records.

    ``changed_at`` maps ``address``, ``phone``, and ``email`` to when each last changed after the
    state verified the group, so the state never saw its current value. A detail that has not
    changed since is left out.
    """

    state_code: str
    verified_at: datetime
    entered_by: str | None
    changed_at: dict[ProfileDetail, datetime]


class PersonalInformationOut(BaseModel):
    """What the PA entered about themselves. Reading it needs the ``read_private`` permission."""

    legal_name: str
    date_of_birth: date | None
    correspondence_email: str | None
    phone: str | None
    residence_line1: str | None
    residence_line2: str | None
    residence_city: str | None
    residence_region: str | None
    residence_postal_code: str | None
    other_names: list[str]
    npi: str | None
    nccpa_certification_number: str | None
    nccpa_certification_status: str | None
    nccpa_certification_expires_on: date | None
    pa_program_name: str | None
    pa_program_graduation_year: int | None
    # Only the groups a state has verified.
    verified: dict[ProfileFieldGroup, GroupVerification]


class CertificationLookupOut(BaseModel):
    """What NCCPA last answered about the certification number the PA gave.

    ``outcome`` is ``found``, ``no_match`` when NCCPA has no such PA, or ``failed`` when NCCPA
    could not be asked. The status and dates are null unless it is ``found``, and NCCPA leaves
    the dates out for some PAs. ``last_name_differs`` says NCCPA's last name for the PA is not
    the one the PA gave, compared without regard to capitals or surrounding spaces.
    """

    outcome: LookupOutcome
    fetched_at: datetime
    status: CertificationStatus | None
    certified_on: date | None
    expires_on: date | None
    last_name_differs: bool


class AcceptedStatementOut(BaseModel):
    """A statement the PA agreed to, with the words they agreed to."""

    code: str
    text: str
    accepted_at: datetime


class InformationRequestOut(BaseModel):
    """A request the state made, and the PA's reply with the files sent with it.

    ``asked_by`` is the name of who asked, or null when the system recorded the request, and
    ``asked_by_caller`` says it was the caller. ``replied_at`` is null until the PA resubmits.
    """

    requested_at: datetime
    asked_by: str | None
    asked_by_caller: bool
    note: str | None
    replied_at: datetime | None
    reply: str | None
    documents: list[DocumentOut]


class EarlierDenialOut(BaseModel):
    """An earlier application from the same PA that this state found not eligible."""

    practitioner_id: UUID
    opened_at: datetime
    decided_at: datetime


class DenialReasonOut(BaseModel):
    """A reason a state may give for finding a PA not eligible."""

    code: str
    label: str


class ApplicationCaseOut(ApplicationRowOut):
    """One application as the staff reviewing it see it.

    ``certification`` is null until NCCPA has been asked, which happens shortly after the PA
    submits, and stays null for a PA who gave no certification number.
    ``information_requests`` is newest first. ``answer_by_if_asked`` is the last day the state
    must have the PA's answer if it asks for information: 60 days from the day the state received
    the application, however often it asks (Rule 3 §3.7(a)(1)). ``may_review`` says whether the caller may ask
    for information or record a decision now: they hold ``write`` and the application is submitted.
    ``may_withdraw`` says whether they may withdraw it now: they hold ``write`` and the
    application is incomplete.
    ``may_find_eligible`` says whether that decision may be eligible, which also needs a license
    to link to the PA: the state's record, or one FSMB reported, under the number the PA gave.
    ``denial_reasons`` are the reasons to choose from for a decision of not eligible.
    """

    model_config = ConfigDict(json_schema_extra=example(**_EXAMPLE_CASE))

    license: LicenseComparisonOut
    personal: PersonalInformationOut
    certification: CertificationLookupOut | None
    statements: list[AcceptedStatementOut]
    sworn_name: str | None
    sworn_at: datetime | None
    information_requests: list[InformationRequestOut]
    earlier_denial: EarlierDenialOut | None
    answer_by_if_asked: date
    may_review: bool
    may_withdraw: bool
    may_find_eligible: bool
    denial_reasons: list[DenialReasonOut]


@states.get(
    '',
    name="List a state's applications to review",
    description=(
        'The applications naming this state as the state of qualifying license that it has not '
        'decided: submitted, or waiting on the PA. Oldest first by default.'
    ),
)
async def list_applications_to_review(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.READ_GENERAL, state_param='state_code')],
    query: Annotated[PageQuery, page_query('opened_at', default_sort='opened_at')],
    session: Session,
) -> Paged[ApplicationRowOut]:
    """Return one page of the applications waiting on this state or on the PA."""
    return await _list_applications_in_statuses(session, state_code, _UNDECIDED_STATUSES, query)


@states.get(
    '/decided',
    name="List a state's decided applications",
    description=(
        'The applications this state found eligible or not eligible, including those whose '
        'eligibility later ended, and those that were withdrawn before a decision. Newest '
        'first by default, by the day each was decided or withdrawn. It is a list of its own, '
        'not a filter on the list to review, because the two are ordered differently.'
    ),
)
async def list_decided_applications(
    state_code: StateCodeInPath,
    _caller: Annotated[User, require(Permission.READ_GENERAL, state_param='state_code')],
    query: Annotated[PageQuery, page_query('decided_at', default_sort='-decided_at')],
    session: Session,
) -> Paged[ApplicationRowOut]:
    """Return one page of the applications this state has finished with: decided or withdrawn."""
    return await _list_applications_in_statuses(session, state_code, _DECIDED_STATUSES, query)


@states.get(
    '/{application_id}',
    name="Get one of a state's applications",
    description=(
        "One application with the PA's details, the license they gave beside the state's "
        'record, the statements they agreed to, and each request for information with its '
        'reply. Each read is written to the audit log.'
    ),
    responses=NOT_FOUND_RESPONSE,
)
async def get_application_case(
    state_code: StateCodeInPath,
    application_id: ApplicationId,
    caller: Annotated[User, require(Permission.READ_PRIVATE, state_param='state_code')],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    session: Session,
) -> Data[ApplicationCaseOut]:
    """Return one application for review, and record that the caller read it."""
    application = await get_application_in_state_or_404(session, state_code, application_id)
    await audit_log.write_audit_entry(session, ctx, 'participation_application.read', application)
    await session.commit()
    return Data(data=await _build_case_response(session, application, caller, state_code))


async def get_application_in_state_or_404(
    session: AsyncSession, state_code: str, application_id: UUID, *, for_update: bool = False
) -> ParticipationApplication:
    """Return the state's application with this public ID. Raises ``404 NOT_FOUND`` when there is none, it is a draft, or it names another state.

    ``for_update`` locks the row until the transaction ends, for a caller that is about to change it.
    """
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.public_id) == application_id, is_received_by_state(state_code)
    )
    if for_update:
        statement = statement.with_for_update()
    application = (await session.scalars(statement)).one_or_none()
    if application is None:
        raise AppError(404, ErrorCode.NotFound, ['No such application in this state'])
    return application


async def _list_applications_in_statuses(
    session: AsyncSession,
    state_code: str,
    statuses: tuple[ApplicationStatus, ...],
    query: PageQuery,
) -> Paged[ApplicationRowOut]:
    """Return one page of the state's applications whose status is one of ``statuses``, sorted as ``query`` asks."""
    statement = select(ParticipationApplication).where(
        is_received_by_state(state_code), col(ParticipationApplication.status).in_(statuses)
    )
    applications, total = await paginate(
        session,
        statement,
        query,
        columns={
            'opened_at': col(ParticipationApplication.opened_at),
            # A withdrawn application has no decision, so its place is the day it was withdrawn.
            'decided_at': func.coalesce(
                col(ParticipationApplication.withdrawn_at),
                col(ParticipationApplication.decided_at),
            ),
        },
        tiebreaker=col(ParticipationApplication.id),
    )
    rows = await build_application_rows(session, applications)
    return Paged(data=rows, page=query.build_page(total))


async def build_application_rows(
    session: AsyncSession, applications: list[ParticipationApplication]
) -> list[ApplicationRowOut]:
    """Return each application as a state's list shows it, in the order given."""
    practitioners = await _get_practitioners_by_id(
        session, {application.practitioner_id for application in applications}
    )
    today = await get_compact_today(session)
    time_zone = await get_reference_time_zone(session)
    return [
        ApplicationRowOut(
            **await _build_application_row_fields(
                session, application, practitioners[application.practitioner_id], today, time_zone
            )
        )
        for application in applications
    ]


async def _get_practitioners_by_id(
    session: AsyncSession, practitioner_ids: set[int]
) -> dict[int, Practitioner]:
    """Return the practitioners with these IDs, keyed by ID."""
    statement = select(Practitioner).where(col(Practitioner.id).in_(practitioner_ids))
    practitioners = (await session.scalars(statement)).all()
    return {p.id: p for p in practitioners}  # type: ignore[misc]  # a loaded practitioner has its id


async def _build_application_row_fields(
    session: AsyncSession,
    application: ParticipationApplication,
    practitioner: Practitioner,
    today: date,
    time_zone: ZoneInfo,
) -> dict[str, Any]:
    """Return the fields of ``ApplicationRowOut`` for one application, which the list and the single application share.

    ``today`` and ``time_zone`` are the compact's, which the ages and deadlines are counted in.
    """
    opened_at = get_received_at(application)
    return {
        'id': application.public_id,
        'practitioner_id': practitioner.public_id,
        'name': join_name_parts(practitioner.legal_first_name, practitioner.legal_last_name),
        'status': application.status,
        'opened_at': opened_at,
        'age_days': days_between(compact_date_at(opened_at, time_zone), today),
        'decided_at': application.decided_at,
        'withdrawn_at': application.withdrawn_at,
        **await _build_open_request_fields(session, application, opened_at, today, time_zone),
    }


async def _build_open_request_fields(
    session: AsyncSession,
    application: ParticipationApplication,
    opened_at: datetime,
    today: date,
    time_zone: ZoneInfo,
) -> dict[str, Any]:
    """Return the row's fields about the request the PA has not answered, which are empty when there is none."""
    if application.status != ApplicationStatus.INFO_REQUESTED:
        return {
            'requested_at': None,
            'resubmit_by': None,
            'days_left': None,
            'is_incomplete': False,
        }
    application_id: int = application.id  # type: ignore[assignment]  # a loaded application has its id
    request = await get_latest_information_request(session, application_id)
    resubmit_by = get_resubmit_by_date(opened_at, time_zone)
    return {
        'requested_at': request.took_effect_at,  # type: ignore[union-attr]  # an application waiting on the PA always has the request that put it there
        'resubmit_by': resubmit_by,
        'days_left': max(days_between(today, resubmit_by), 0),
        'is_incomplete': is_past_resubmit_by_date(opened_at, today, time_zone),
    }


async def _build_case_response(
    session: AsyncSession, application: ParticipationApplication, caller: User, state_code: str
) -> ApplicationCaseOut:
    """Build the whole application as a reviewer reads it.

    Whether ``caller`` holds ``write`` in the state decides whether the response says they may
    review the application or withdraw it.
    """
    may_write = Permission.WRITE in get_held_permissions(caller, state_code)
    practitioner = await session.get_one(Practitioner, application.practitioner_id)
    today, time_zone = await get_compact_today(session), await get_reference_time_zone(session)
    application_id = get_application_id(application)
    earlier = await find_earlier_denial(session, application)
    may_review = may_write and application.status == ApplicationStatus.SUBMITTED
    license = await _compare_claimed_license_with_record(session, application)
    row = await _build_application_row_fields(session, application, practitioner, today, time_zone)
    return ApplicationCaseOut(
        **row,
        license=license,
        personal=await build_personal_information(session, practitioner),
        certification=await _build_certification_lookup(session, application_id, practitioner),
        statements=await get_accepted_statements(session, application_id),
        sworn_name=application.sworn_name,
        sworn_at=application.sworn_at,
        information_requests=await _list_requests_newest_first(session, application_id, caller),
        earlier_denial=_build_earlier_denial_response(practitioner, earlier),
        answer_by_if_asked=get_resubmit_by_date(get_received_at(application), time_zone),
        may_review=may_review,
        may_withdraw=may_write and row['is_incomplete'],
        may_find_eligible=may_review and _has_license_to_link(license),
        denial_reasons=await _list_denial_reasons_to_choose_from(session),
    )


async def _list_denial_reasons_to_choose_from(session: AsyncSession) -> list[DenialReasonOut]:
    """Return the reasons a reviewer may give for finding a PA not eligible, in the order they are offered."""
    return [
        DenialReasonOut(code=reason.code, label=reason.label)
        for reason in await list_eligibility_denial_reasons(session)
    ]


def _has_license_to_link(license: LicenseComparisonOut) -> bool:
    """Return whether the state, or FSMB, has a license under the number the PA gave."""
    reported = license.fsmb.licenses if license.fsmb else []
    return license.on_record is not None or any(found.number_matches for found in reported)


def _build_earlier_denial_response(
    practitioner: Practitioner, earlier: ParticipationApplication | None
) -> EarlierDenialOut | None:
    """Build the response for ``earlier``, an application of the PA's the same state denied before, or None when there is none."""
    if earlier is None:
        return None
    return EarlierDenialOut(
        practitioner_id=practitioner.public_id,
        opened_at=get_received_at(earlier),
        decided_at=earlier.decided_at,  # type: ignore[arg-type]  # the database requires a decision date on every decided application
    )


async def _list_requests_newest_first(
    session: AsyncSession, application_id: int, caller: User
) -> list[InformationRequestOut]:
    requests = await list_information_requests(session, application_id)
    names = await get_names_of_users(session, {request.asked_by_user_id for request in requests})
    return [
        _build_information_request_response(request, names[request.asked_by_user_id], caller)
        for request in reversed(requests)
    ]


def _build_information_request_response(
    request: InformationRequest, asked_by: str | None, caller: User
) -> InformationRequestOut:
    """Build the response for one request the state made, with the PA's reply and its documents."""
    return InformationRequestOut(
        requested_at=request.requested_at,
        asked_by=asked_by,
        asked_by_caller=request.asked_by_user_id == caller.id,
        note=request.note,
        replied_at=request.replied_at,
        reply=request.reply,
        documents=[DocumentOut.model_validate(document) for document in request.documents],
    )


async def _compare_claimed_license_with_record(
    session: AsyncSession, application: ParticipationApplication
) -> LicenseComparisonOut:
    """Return the license the PA gave beside the state's record of it and FSMB's, with whether the number and expiry match.

    A record that is linked to another PA does not count as a match.
    """
    license = await find_license_on_record(
        session, application.qualifying_license_state_code, application.claimed_license_number
    )
    on_record = await _build_license_on_record(session, license) if license else None
    belongs_to_another_pa = license is not None and license.practitioner_id not in (
        None,
        application.practitioner_id,
    )
    license_to_match = None if belongs_to_another_pa else license
    return LicenseComparisonOut(
        claimed_number=application.claimed_license_number,
        claimed_expires_on=application.claimed_license_expires_on,
        on_record=on_record,
        number_matches=license_to_match is not None,
        expiry_matches=(
            license_to_match is not None
            and license_to_match.expires_on == application.claimed_license_expires_on
        ),
        on_record_belongs_to_another_pa=belongs_to_another_pa,
        fsmb=await _build_fsmb_lookup(session, application),
    )


async def _build_fsmb_lookup(
    session: AsyncSession, application: ParticipationApplication
) -> FsmbLookupOut | None:
    """Return FSMB's latest answer for this application, or None when FSMB has not been asked."""
    lookup = await find_latest_lookup(session, get_application_id(application), LookupProvider.FSMB)
    if lookup is None:
        return None
    state = await session.get_one(State, application.qualifying_license_state_code)
    return FsmbLookupOut(
        outcome=LookupOutcome(lookup.outcome),
        fetched_at=lookup.fetched_at,
        as_of=lookup.result.get('as_of'),
        licenses=[
            _compare_claimed_license_with_fsmb_license(application, license)
            for license in pick_licenses_issued_by_state(lookup, state)
        ],
    )


def _compare_claimed_license_with_fsmb_license(
    application: ParticipationApplication, license: dict[str, Any]
) -> FsmbLicenseOut:
    """Return one license FSMB reported, with whether its number and expiry match what the PA gave.

    ``license`` is one entry of a stored FSMB answer. The numbers are compared as
    ``normalize_license_number`` returns them, as they are with the state's record.
    """
    expires_on = license['expiration_date']
    claimed_expires_on = application.claimed_license_expires_on
    reported_number, claimed_number = license['license_number'], application.claimed_license_number
    return FsmbLicenseOut(
        license_number=license['license_number'],
        license_type=license['license_type'],
        status=license['status'],
        issued_on=license['issue_date'],
        expires_on=expires_on,
        reported_on=license['report_date'],
        number_matches=bool(reported_number and claimed_number)
        and normalize_license_number(reported_number) == normalize_license_number(claimed_number),
        expiry_matches=claimed_expires_on is not None
        and expires_on == claimed_expires_on.isoformat(),
    )


async def _build_license_on_record(
    session: AsyncSession, license: QualifyingLicense
) -> LicenseOnRecordOut:
    """Build the response for the state's own record of a license, with whether it is in effect today."""
    return LicenseOnRecordOut(
        license_number=license.license_number,
        expires_on=license.expires_on,
        issued_on=license.issued_on,
        status=await get_qualifying_license_status(session, license.id),
        is_unrestricted=license.is_unrestricted,
        source=LicenseSource(license.source),
        as_of=license.updated_at or license.created_at,
    )


async def build_personal_information(
    session: AsyncSession, practitioner: Practitioner
) -> PersonalInformationOut:
    """Return what the PA entered about themselves, with the other names they list now."""
    return PersonalInformationOut.model_validate(
        {
            **practitioner.model_dump(),
            'legal_name': join_name_parts(
                practitioner.legal_first_name,
                practitioner.legal_middle_name,
                practitioner.legal_last_name,
                practitioner.name_suffix,
            ),
            'other_names': await _get_other_names(session, practitioner),
            'verified': await _get_group_verifications(session, practitioner),
        }
    )


async def _get_group_verifications(
    session: AsyncSession, practitioner: Practitioner
) -> dict[ProfileFieldGroup, GroupVerification]:
    """Return the verification of each group a state has verified, keyed by group."""
    verified_groups: list[ProfileFieldGroup] = [
        group
        for group in PROFILE_FIELD_GROUPS
        if getattr(practitioner, f'{group}_verified_at') is not None
    ]
    entered_by = {getattr(practitioner, f'{group}_entered_by') for group in verified_groups}
    names = await get_names_of_users(session, entered_by - {None})
    changed_at = await find_changes_since_verification(session, practitioner)
    if practitioner.user_id in names:
        names[practitioner.user_id] = join_name_parts(
            practitioner.legal_first_name, practitioner.legal_last_name
        )
    return {
        group: GroupVerification(
            state_code=getattr(practitioner, f'{group}_verified_by_state'),
            verified_at=getattr(practitioner, f'{group}_verified_at'),
            entered_by=names.get(getattr(practitioner, f'{group}_entered_by')),
            changed_at=changed_at.get(group, {}),
        )
        for group in verified_groups
    }


async def _build_certification_lookup(
    session: AsyncSession, application_id: int, practitioner: Practitioner
) -> CertificationLookupOut | None:
    """Return NCCPA's latest answer for this application, or None when NCCPA has not been asked."""
    lookup = await find_latest_lookup(session, application_id, LookupProvider.NCCPA)
    if lookup is None:
        return None
    found = lookup.result
    return CertificationLookupOut(
        outcome=LookupOutcome(lookup.outcome),
        fetched_at=lookup.fetched_at,
        status=found.get('certification_status'),
        certified_on=found.get('certification_date'),
        expires_on=found.get('expiration_date'),
        last_name_differs=lookup.outcome == LookupOutcome.FOUND
        and _trim_and_casefold_name(found.get('last_name'))
        != _trim_and_casefold_name(practitioner.legal_last_name),
    )


def _trim_and_casefold_name(name: str | None) -> str:
    """Return ``name`` without surrounding spaces and with its capitals folded, so two spellings compare equal. None is ''."""
    return (name or '').strip().casefold()


async def _get_other_names(session: AsyncSession, practitioner: Practitioner) -> list[str]:
    """Return the other names the PA lists now, each as one string, in the order they were added."""
    statement = (
        select(PractitionerOtherName)
        .where(
            col(PractitionerOtherName.practitioner_id) == practitioner.id,
            col(PractitionerOtherName.removed_at).is_(None),
        )
        .order_by(col(PractitionerOtherName.id))
    )
    return [
        join_name_parts(name.first_name, name.middle_name, name.last_name, name.name_suffix)
        for name in (await session.scalars(statement)).all()
    ]


async def get_accepted_statements(
    session: AsyncSession, application_id: int
) -> list[AcceptedStatementOut]:
    """Return the statements the PA last agreed to on this application, one per code, in the order the PA saw them."""
    accepted = ParticipationApplicationAttestation
    rows = (
        await session.execute(
            select(accepted, Attestation)
            .join(
                Attestation,
                (col(Attestation.code) == col(accepted.attestation_code))
                & (col(Attestation.version) == col(accepted.attestation_version)),
            )
            .where(col(accepted.participation_application_id) == application_id)
            .order_by(col(Attestation.sort_order), col(accepted.accepted_at))
        )
    ).all()
    latest = {attestation.code: (acceptance, attestation) for acceptance, attestation in rows}
    return [
        AcceptedStatementOut(
            code=attestation.code, text=attestation.text, accepted_at=acceptance.accepted_at
        )
        for acceptance, attestation in latest.values()
    ]
