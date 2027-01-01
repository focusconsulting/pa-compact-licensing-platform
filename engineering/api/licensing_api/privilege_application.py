"""Applying for privileges: the states an eligible PA can choose, and one request for each state they choose.

A request starts awaiting payment. Paying for it (``checkout.py``) sends it to the remote state.
Applying again to a state withdraws the PA's unpaid request there, so the PA can correct what they
sent.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.checkout import expire_open_checkouts
from licensing_api.days import get_compact_today
from licensing_api.errors import AppError, ErrorCode
from licensing_api.payments import PaymentProvider
from licensing_api.repo import history
from licensing_api.repo.attestation import (
    JURISPRUDENCE_ATTESTATION_CODE,
    Attestation,
    AttestationAppliesTo,
    PrivilegeRequestAttestation,
    select_current_attestations,
)
from licensing_api.repo.base import utc_now
from licensing_api.repo.document import Document, DocumentOwnerType
from licensing_api.repo.document_owner import attach_document_to_owner
from licensing_api.repo.domain_event import EventType, emit_event
from licensing_api.repo.fee import FeeType, get_fee_cents_in_force, get_fee_row_in_force
from licensing_api.repo.participation_application import (
    ApplicationStatus,
    ParticipationApplication,
)
from licensing_api.repo.privilege import Privilege
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.privilege_request_transition import move_privilege_request_to_status
from licensing_api.repo.qualifying_license import QualifyingLicense
from licensing_api.repo.state import ProofRequirement, State
from licensing_api.repo.status import (
    CompactEligibility,
    LicenseComputedStatus,
    PrivilegeComputedStatus,
    PrivilegeStatus,
    QualifyingLicenseStatus,
)
from licensing_api.repo.user import User
from licensing_api.uploads import get_clean_unattached_uploads

if TYPE_CHECKING:
    # Annotations only: licensing_api.context imports the repo package, so a runtime import would be circular.
    from licensing_api.context import ChangeContext

MAX_STATES_PER_APPLICATION = 20

# A privilege in one of these statuses is still held, so the PA cannot apply in its state again.
_HELD_PRIVILEGE_STATUSES = (PrivilegeComputedStatus.ACTIVE, PrivilegeComputedStatus.ENCUMBERED)


@dataclass(frozen=True)
class StateChoice:
    """A state the PA can apply to, and the two fees a request there costs today."""

    state: State
    privilege_fee_cents: int
    administrative_fee_cents: int


@dataclass(frozen=True)
class PrivilegeOptions:
    """What an eligible PA can apply for, and why the other member states are not on the list."""

    application: ParticipationApplication
    qualifying_license: QualifyingLicense
    # The license's expiry, which a privilege issued now would expire on (Rule 3 §3.5(a)).
    expires_on: date
    choices: list[StateChoice]
    held_or_applied_to: list[str]
    not_open: list[str]


async def read_privilege_options(
    session: AsyncSession, practitioner_id: int, *, lock: bool = False
) -> PrivilegeOptions:
    """Return the states the PA can apply to now, in name order.

    A live member state is on the list unless it issued the PA's qualifying license, the PA
    holds a privilege there, or the PA has a paid request there awaiting a decision. A member
    state that is not live, or has no privilege fee set, is not open yet. ``lock`` holds the
    PA's eligible application until the transaction ends, so two requests to apply run one
    after the other. Raises ``409 NOT_ELIGIBLE_FOR_PRIVILEGES``, also when the license is not
    active today or the state has not recorded when it expires.
    """
    application = await _get_eligible_application(session, practitioner_id, lock=lock)
    qualifying_license = await session.get_one(QualifyingLicense, application.qualifying_license_id)
    license_status = await session.get(QualifyingLicenseStatus, qualifying_license.id)
    if license_status is None or license_status.status != LicenseComputedStatus.ACTIVE:
        raise AppError(409, ErrorCode.NotEligibleForPrivileges, ['Your license is not active'])
    expires_on = qualifying_license.expires_on
    if expires_on is None:
        raise AppError(
            409,
            ErrorCode.NotEligibleForPrivileges,
            ['Your state has not recorded when your license expires'],
        )
    held_or_applied_to = await _get_states_held_or_applied_to(session, practitioner_id)
    today = await get_compact_today(session)
    administrative_fee = await get_fee_cents_in_force(
        session, state_code=None, fee_type=FeeType.PRIVILEGE, on=today
    )
    members = await session.scalars(
        select(State).where(col(State.is_member)).order_by(col(State.name))
    )
    choices, not_open = [], []
    for state in members:
        if state.code == qualifying_license.state_code or state.code in held_or_applied_to:
            continue
        fee = await get_fee_row_in_force(
            session, state_code=state.code, fee_type=FeeType.PRIVILEGE, on=today
        )
        if not state.is_live or fee is None:
            not_open.append(state.code)
        else:
            choices.append(StateChoice(state, fee.amount_cents, administrative_fee))
    return PrivilegeOptions(
        application,
        qualifying_license,
        expires_on,
        choices,
        sorted(held_or_applied_to),
        not_open,
    )


async def apply_for_privileges(
    session: AsyncSession,
    ctx: ChangeContext,
    caller: User,
    provider: PaymentProvider,
    *,
    practitioner_id: int,
    state_codes: Collection[str],
    accepted_versions: Mapping[str, int],
    sworn_name: str,
    proof_document_ids: Mapping[str, UUID],
) -> list[PrivilegeRequest]:
    """Create a request awaiting payment in each state, in the caller's transaction.

    Each request records the attestations the PA accepted for it, the sworn statement, and the
    license expiry it would expire on, and owns the proof its state asked for. The PA's unpaid
    request in each state, if any, is withdrawn, and a checkout open for it is ended. Raises
    ``AppError`` when the PA is not eligible, a state is not one they can choose, an
    attestation is missing or out of date, a proof is missing, extra, or not clean, or an
    unpaid request was paid for in a checkout the provider has not yet reported, and
    ``PaymentProviderError``.
    """
    options = await read_privilege_options(session, practitioner_id, lock=True)
    choices = {choice.state.code: choice.state for choice in options.choices}
    unavailable = sorted(set(state_codes) - set(choices))
    if unavailable:
        raise AppError(
            409,
            ErrorCode.StateNotAvailable,
            [f'You cannot apply for a privilege in {code}' for code in unavailable],
        )
    states = [choices[code] for code in sorted(state_codes)]
    attestations = await _get_attestations_accepted(session, states, accepted_versions)
    proofs = await _get_proofs_sent(session, caller, states, proof_document_ids)
    await _withdraw_unpaid_requests(session, ctx, provider, practitioner_id, state_codes)
    sworn_at = utc_now()
    requests = []
    for state in states:
        request = PrivilegeRequest(
            participation_application_id=options.application.id,  # type: ignore[arg-type]  # a stored application has an id
            practitioner_id=practitioner_id,
            remote_state_code=state.code,
            qualifying_license_id=options.qualifying_license.id,  # type: ignore[arg-type]  # a stored license has an id
            ql_expires_on_snapshot=options.expires_on,
            sworn_name=sworn_name,
            sworn_at=sworn_at,
            created_by=ctx.user_id,
        )
        session.add(request)
        await history.write_history(session, ctx, request, before=None)
        await emit_event(session, ctx, EventType.PRIVILEGE_SELECTED, request)
        session.add_all(
            PrivilegeRequestAttestation(
                privilege_request_id=request.id,  # type: ignore[arg-type]  # flushed by write_history
                attestation_code=attestation.code,
                attestation_version=attestation.version,
                created_by=ctx.user_id,
            )
            for attestation in attestations
            if attestation.code != JURISPRUDENCE_ATTESTATION_CODE
            or state.jurisprudence_requirement == ProofRequirement.ATTESTATION
        )
        if state.code in proofs:
            await attach_document_to_owner(
                session,
                ctx,
                proofs[state.code],
                owner_type=DocumentOwnerType.PRIVILEGE_REQUEST,
                owner_id=request.id,  # type: ignore[arg-type]  # flushed by write_history
            )
        requests.append(request)
    return requests


async def _get_eligible_application(
    session: AsyncSession, practitioner_id: int, *, lock: bool
) -> ParticipationApplication:
    """Return the PA's eligible application. Raises ``409 NOT_ELIGIBLE_FOR_PRIVILEGES`` when there is none or the two-year bar applies (ML §4.A(8))."""
    eligibility = await session.get(CompactEligibility, practitioner_id)
    if eligibility is not None and eligibility.is_barred:
        raise AppError(
            409,
            ErrorCode.NotEligibleForPrivileges,
            ['Two years have not passed since a restriction on your license ended'],
        )
    statement = select(ParticipationApplication).where(
        col(ParticipationApplication.practitioner_id) == practitioner_id,
        col(ParticipationApplication.status) == ApplicationStatus.ELIGIBLE,
    )
    application = (
        await session.scalars(statement.with_for_update() if lock else statement)
    ).one_or_none()
    if application is None:
        raise AppError(
            409, ErrorCode.NotEligibleForPrivileges, ['Your state has not found you eligible']
        )
    return application


async def _withdraw_unpaid_requests(
    session: AsyncSession,
    ctx: ChangeContext,
    provider: PaymentProvider,
    practitioner_id: int,
    state_codes: Collection[str],
) -> None:
    """Withdraw the PA's requests awaiting payment in ``state_codes``, ending any checkout still open for them first."""
    unpaid = (
        await session.scalars(
            select(PrivilegeRequest)
            .where(
                col(PrivilegeRequest.practitioner_id) == practitioner_id,
                col(PrivilegeRequest.remote_state_code).in_(state_codes),
                col(PrivilegeRequest.status) == PrivilegeRequestStatus.PENDING_PAYMENT,
            )
            .order_by(col(PrivilegeRequest.id))
            .with_for_update()
        )
    ).all()
    await expire_open_checkouts(session, ctx, provider, unpaid)
    withdrawn_at = utc_now()
    for request in unpaid:
        await move_privilege_request_to_status(
            session,
            ctx,
            request,
            PrivilegeRequestStatus.WITHDRAWN,
            EventType.PRIVILEGE_WITHDRAWN,
            withdrawn_at=withdrawn_at,
        )


async def _get_states_held_or_applied_to(session: AsyncSession, practitioner_id: int) -> set[str]:
    """Return the states where the PA holds a privilege or has a paid request awaiting a decision."""
    requested = await session.scalars(
        select(PrivilegeRequest.remote_state_code).where(
            col(PrivilegeRequest.practitioner_id) == practitioner_id,
            col(PrivilegeRequest.status) == PrivilegeRequestStatus.SUBMITTED,
        )
    )
    held = await session.scalars(
        select(Privilege.remote_state_code)
        .join(PrivilegeStatus, col(PrivilegeStatus.privilege_id) == col(Privilege.id))
        .where(
            col(Privilege.practitioner_id) == practitioner_id,
            col(PrivilegeStatus.status).in_(_HELD_PRIVILEGE_STATUSES),
        )
    )
    return {*requested, *held}


async def _get_attestations_accepted(
    session: AsyncSession, states: Collection[State], accepted_versions: Mapping[str, int]
) -> list[Attestation]:
    """Return the current privilege attestations the chosen states ask for.

    Every state asks for each one except ``jurisprudence``, which only a state whose
    jurisprudence requirement is an attestation asks for. Raises ``409
    ATTESTATIONS_OUT_OF_DATE``, naming the codes, unless the PA accepted the current version
    of each.
    """
    asks_for_jurisprudence = any(
        state.jurisprudence_requirement == ProofRequirement.ATTESTATION for state in states
    )
    current = await session.scalars(select_current_attestations(AttestationAppliesTo.PRIVILEGE))
    asked_for = [
        attestation
        for attestation in current
        if attestation.code != JURISPRUDENCE_ATTESTATION_CODE or asks_for_jurisprudence
    ]
    out_of_date = [a.code for a in asked_for if accepted_versions.get(a.code) != a.version]
    if out_of_date:
        raise AppError(409, ErrorCode.AttestationsOutOfDate, out_of_date)
    return asked_for


async def _get_proofs_sent(
    session: AsyncSession,
    caller: User,
    states: Collection[State],
    proof_document_ids: Mapping[str, UUID],
) -> dict[str, Document]:
    """Return the uploaded proof for each chosen state whose jurisprudence requirement is an upload.

    Raises ``422 VALIDATION_ERROR`` when a state that asks for proof has none, a state that
    does not has one, or one document is sent for two states; and whatever
    ``get_clean_unattached_uploads`` raises.
    """
    asking = {
        s.code for s in states if s.jurisprudence_requirement == ProofRequirement.PROOF_UPLOAD
    }
    problems = [
        *(f'Send the proof {code} asks for' for code in sorted(asking - set(proof_document_ids))),
        *(f'{code} asks for no proof' for code in sorted(set(proof_document_ids) - asking)),
    ]
    if len(set(proof_document_ids.values())) != len(proof_document_ids):
        problems.append('Send a separate document for each state')
    if problems:
        raise AppError(422, ErrorCode.ValidationError, problems)
    documents = await get_clean_unattached_uploads(session, caller, proof_document_ids.values())
    by_id = {document.public_id: document for document in documents}
    return {code: by_id[document_id] for code, document_id in proof_document_ids.items()}
