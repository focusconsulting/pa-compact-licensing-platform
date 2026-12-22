"""Routes for a PA applying for privileges."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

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
)
from licensing_api.repo.privilege_request import PrivilegeRequestStatus
from licensing_api.repo.user import User
from licensing_api.responses import Data, example
from licensing_api.routes.application import AttestationAccept

me = APIRouter(prefix='/privilege-requests')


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
