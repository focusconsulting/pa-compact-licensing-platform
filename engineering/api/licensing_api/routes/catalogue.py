"""Routes for the public configuration the application form reads: the current attestations and the list of states."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from licensing_api.dependencies import get_db_session
from licensing_api.permissions import public
from licensing_api.repo.attestation import AttestationAppliesTo, select_current_attestations
from licensing_api.repo.state import State
from licensing_api.responses import Data, example

router = APIRouter()


class AttestationOut(BaseModel):
    """The current version of an attestation. Accept it by ``code`` and ``version``."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra=example(
            code='truthfulness',
            version=1,
            applies_to=AttestationAppliesTo.PARTICIPATION,
            text='I swear that the information in this application is true and accurate.',
        ),
    )

    code: str
    version: int
    applies_to: AttestationAppliesTo
    text: str


class StateOut(BaseModel):
    """A state and what PAs can do there.

    PAs can request a privilege in a live member state, and join the compact with a license from
    one that also accepts applications to join (a state of qualifying license).
    """

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra=example(
            code='KS',
            name='Kansas',
            is_member=True,
            is_live=True,
            accepts_sql_applications=True,
            practice_requirements_url='https://ks.example/pa-practice',
        ),
    )

    code: str
    name: str
    is_member: bool
    is_live: bool
    accepts_sql_applications: bool
    practice_requirements_url: str | None


@router.get(
    '/attestations',
    name='List current attestations',
    description='The current version of each attestation that applies in every state, in the order to show them.',
    dependencies=[public()],
)
async def list_attestations(
    applies_to: AttestationAppliesTo,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[AttestationOut]]:
    """Return the current attestations for participation applications or for privilege requests. Public, because every applicant reads these texts."""
    attestations = (await session.scalars(select_current_attestations(applies_to))).all()
    return Data(data=[AttestationOut.model_validate(a) for a in attestations])


@router.get(
    '/states',
    name='List states',
    description='Every US jurisdiction, by name, with its membership, whether it is live, whether it accepts applications to join, and its practice requirements link.',
    dependencies=[public()],
)
async def list_states(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[list[StateOut]]:
    """Return every state. Public, because which states are members, and which are taking applications, is published."""
    states = (await session.scalars(select(State).order_by(col(State.name)))).all()
    return Data(data=[StateOut.model_validate(s) for s in states])
