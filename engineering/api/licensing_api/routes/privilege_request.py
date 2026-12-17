"""Routes for a PA applying for privileges."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.checkout import price_fees
from licensing_api.consts import StateCode
from licensing_api.context import ChangeContext, get_change_context
from licensing_api.dependencies import get_db_session, get_payment_provider
from licensing_api.errors import AppError, ErrorCode
from licensing_api.payments import PaymentProvider, PaymentProviderError
from licensing_api.permissions import Permission, require
from licensing_api.practitioners import get_own_practitioner_id
from licensing_api.privilege_application import (
    MAX_STATES_PER_APPLICATION,
    apply_for_privileges,
    read_privilege_options,
)
from licensing_api.repo.privilege_request import PrivilegeRequest, PrivilegeRequestStatus
from licensing_api.repo.state import ProofRequirement
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.application import AttestationAccept

me = APIRouter(prefix='/privilege-requests')


class StateChoiceOut(BaseModel):
    """A state the PA can apply to, what it asks for, and what a request there costs today."""

    code: str
    name: str
    privilege_fee_cents: int = Field(description="The state's own fee")
    administrative_fee_cents: int = Field(description="The Commission's fee")
    jurisprudence_requirement: ProofRequirement = Field(
        description='`attestation`: the PA accepts the `jurisprudence` attestation. '
        '`proof_upload`: the PA uploads proof they met it.'
    )
    practice_requirements_url: str | None


class PrivilegeOptionsOut(BaseModel):
    """What the PA can apply for, and the member states left off the list."""

    model_config = ConfigDict(
        json_schema_extra=example(
            eligible_since='2026-10-20T15:04:05Z',
            qualifying_license_state_code='KS',
            qualifying_license_expires_on='2027-06-30',
            states=[
                {
                    'code': 'OK',
                    'name': 'Oklahoma',
                    'privilege_fee_cents': 10_000,
                    'administrative_fee_cents': 1_000,
                    'jurisprudence_requirement': 'attestation',
                    'practice_requirements_url': 'https://ok.example/pa-practice',
                }
            ],
            held_or_applied_to=['MO'],
            not_open=['TX'],
            max_states=MAX_STATES_PER_APPLICATION,
        )
    )

    eligible_since: datetime = Field(
        description='When the state of qualifying license found the PA eligible'
    )
    qualifying_license_state_code: str
    qualifying_license_expires_on: date
    states: list[StateChoiceOut] = Field(description='In name order')
    held_or_applied_to: list[str] = Field(
        description='States where the PA holds a privilege or has a request awaiting payment or a decision'
    )
    not_open: list[str] = Field(description='Member states that do not take applications yet')
    max_states: int = Field(description='The most states one application can choose')


class PrivilegeApplicationCreate(BaseModel):
    """The states the PA chose, the attestations they accepted, their sworn statement, and the proofs states asked for."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(
            remote_state_codes=['OK'],
            attestations=[{'code': 'supervision_compliance', 'version': 1}],
            sworn=True,
            sworn_name='Pat Morgan',
            proof_document_ids={},
        ),
    )

    remote_state_codes: set[StateCode] = Field(min_length=1, max_length=MAX_STATES_PER_APPLICATION)
    attestations: list[AttestationAccept] = Field(max_length=20)
    sworn: Literal[True]
    sworn_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    proof_document_ids: dict[StateCode, UUID] = Field(
        default_factory=dict,
        max_length=MAX_STATES_PER_APPLICATION,
        description='For each chosen state whose jurisprudence requirement is `proof_upload`, the '
        'unattached upload that proves the PA met it',
    )


class PrivilegeRequestOut(BaseModel):
    """A privilege request the PA made."""

    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
        json_schema_extra=example(
            id='0f9e8d7c-6b5a-4c3d-2e1f-0a9b8c7d6e5f',
            remote_state_code='OK',
            status='pending_payment',
        ),
    )

    id: UUID = Field(validation_alias='public_id')
    remote_state_code: str
    status: PrivilegeRequestStatus


class FeeOut(BaseModel):
    """One fee for one request."""

    paid_to_state_code: str | None = Field(
        description="The state the fee is paid to, or null for the Commission's fee."
    )
    description: str
    amount_cents: int


class RequestToPayOut(BaseModel):
    """A request awaiting payment, the day a privilege issued for it would expire, and its fees."""

    id: UUID
    remote_state_code: str
    expires_on: date | None = Field(
        description='The license expiry recorded when the PA applied. Null if none was recorded; '
        "the privilege then expires on the license's expiry date as of the day it is paid for."
    )
    fees: list[FeeOut]


class AwaitingPaymentOut(BaseModel):
    """The PA's requests awaiting payment, and what paying for them all would cost today."""

    model_config = ConfigDict(
        json_schema_extra=example(
            requests=[
                {
                    'id': '0f9e8d7c-6b5a-4c3d-2e1f-0a9b8c7d6e5f',
                    'remote_state_code': 'OK',
                    'expires_on': '2027-06-30',
                    'fees': [
                        {
                            'paid_to_state_code': 'OK',
                            'description': 'Oklahoma Compact Privilege fee',
                            'amount_cents': 10_000,
                        }
                    ],
                }
            ],
            total_cents=10_000,
        )
    )

    requests: list[RequestToPayOut]
    total_cents: int


@me.get(
    '/options',
    name='List the states I can apply to',
    description='The states you can apply to for a privilege, with their fees and requirements. '
    'Refused with `409 NOT_ELIGIBLE_FOR_PRIVILEGES` unless your state of qualifying license found '
    'you eligible and you are not barred from applying for two years (Model Law §4.A(8)).',
)
async def list_my_privilege_options(
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[PrivilegeOptionsOut]:
    """Return the states the caller can choose, and the member states they cannot."""
    options = await read_privilege_options(session, await get_own_practitioner_id(session, caller))
    return Data(
        data=PrivilegeOptionsOut(
            eligible_since=options.application.decided_at,  # type: ignore[arg-type]  # an eligible application is decided
            qualifying_license_state_code=options.qualifying_license.state_code,
            qualifying_license_expires_on=options.expires_on,
            states=[
                StateChoiceOut(
                    code=choice.state.code,
                    name=choice.state.name,
                    privilege_fee_cents=choice.privilege_fee_cents,
                    administrative_fee_cents=choice.administrative_fee_cents,
                    jurisprudence_requirement=ProofRequirement(
                        choice.state.jurisprudence_requirement
                    ),
                    practice_requirements_url=choice.state.practice_requirements_url,
                )
                for choice in options.choices
            ],
            held_or_applied_to=options.held_or_applied_to,
            not_open=options.not_open,
            max_states=MAX_STATES_PER_APPLICATION,
        )
    )


@me.post(
    '',
    status_code=201,
    name='Apply for privileges',
    description='Creates a request awaiting payment in each state chosen, recording the '
    'attestations accepted, the sworn statement, and the proofs. Pay for them with '
    '`POST /api/me/payments/checkout`. An unpaid request the PA already has in a chosen state '
    'is withdrawn, and its open checkout ended. Refused with `409 NOT_ELIGIBLE_FOR_PRIVILEGES` '
    '(also when the license is not active), '
    '`409 STATE_NOT_AVAILABLE` (a state not in the options), `409 ATTESTATIONS_OUT_OF_DATE` '
    '(naming each attestation not accepted at its current version), `422 VALIDATION_ERROR` (a '
    'proof missing or not asked for), `404 NOT_FOUND` (an unknown document), '
    '`409 DOCUMENT_NOT_CLEAN`, `409 CHECKOUT_ALREADY_PAID` (an unpaid request was already paid '
    'for in a checkout whose payment Stripe has not yet reported), or '
    '`503 PAYMENT_PROVIDER_UNAVAILABLE` (Stripe could not be reached to end an open checkout).',
)
async def apply_for_my_privileges(
    body: PrivilegeApplicationCreate,
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    ctx: Annotated[ChangeContext, Depends(get_change_context)],
    provider: Annotated[PaymentProvider, Depends(get_payment_provider)],
) -> Data[list[PrivilegeRequestOut]]:
    """Create the caller's requests, one per state, and commit."""
    try:
        requests = await apply_for_privileges(
            session,
            ctx,
            caller,
            provider,
            practitioner_id=await get_own_practitioner_id(session, caller),
            state_codes=body.remote_state_codes,
            accepted_versions={a.code: a.version for a in body.attestations},
            sworn_name=body.sworn_name,
            proof_document_ids=body.proof_document_ids,
        )
    except PaymentProviderError as error:
        # Nothing was committed. A call Stripe refused as sent would fail again, so it answers 500.
        if not error.retryable:
            raise
        raise AppError(
            503,
            ErrorCode.PaymentProviderUnavailable,
            ['Your earlier payment page could not be closed. Try again in a few minutes.'],
        ) from error
    await session.commit()
    return Data(data=[PrivilegeRequestOut.model_validate(r) for r in requests])


@me.get(
    '/awaiting-payment',
    name='List my requests awaiting payment',
    description='Your requests awaiting payment, each with its fees as a checkout would charge '
    'them today, and the total.',
)
async def list_my_requests_awaiting_payment(
    caller: Annotated[User, require(Permission.MANAGE_OWN_RECORD)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[AwaitingPaymentOut]:
    """Return what paying for every request the caller has not paid for would cost."""
    practitioner_id = await get_own_practitioner_id(session, caller)
    requests = (
        await session.scalars(
            select(PrivilegeRequest)
            .where(
                col(PrivilegeRequest.practitioner_id) == practitioner_id,
                col(PrivilegeRequest.status) == PrivilegeRequestStatus.PENDING_PAYMENT,
            )
            .order_by(col(PrivilegeRequest.remote_state_code))
        )
    ).all()
    fees = await price_fees(session, requests)
    return Data(
        data=AwaitingPaymentOut(
            requests=[
                RequestToPayOut(
                    id=request.public_id,
                    remote_state_code=request.remote_state_code,
                    expires_on=request.ql_expires_on_snapshot,
                    fees=[
                        FeeOut(
                            paid_to_state_code=fee.payee_state_code,
                            description=fee.description,
                            amount_cents=fee.amount_cents,
                        )
                        for fee in fees
                        if fee.request is request
                    ],
                )
                for request in requests
            ],
            total_cents=sum(fee.amount_cents for fee in fees),
        )
    )
