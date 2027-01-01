"""Routes for public verification: anyone may confirm that a PA holds a compact privilege (SOW §2.1).

The response models list every field the public may see (Rule 4 §4.5(b)-(d)). They forbid
extra fields and are built field by field, so nothing else on a practitioner or a privilege
can reach a response. ``tests/test_public_verification.py`` fails when a model's fields
change, so that making another field public is a deliberate choice.
"""

import logging
from datetime import date
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel.sql.expression import SelectOfScalar

from licensing_api.days import compact_date_at, get_reference_time_zone
from licensing_api.dependencies import get_db_session
from licensing_api.errors import AppError, ErrorCode, ErrorResponse
from licensing_api.permissions import public
from licensing_api.repo.pagination import paginate
from licensing_api.repo.practitioner import Practitioner
from licensing_api.repo.public_verification import (
    HOLDER_SORT_COLUMNS,
    HOLDER_TIEBREAKER_COLUMN,
    get_privilege_holder_by_public_id,
    get_privilege_states_by_practitioner,
    get_privileges_with_status,
    get_state_names_by_code,
    select_privilege_holders_by_name,
    select_privilege_holders_by_privilege_number,
)
from licensing_api.repo.status import PUBLIC_STATUS_BY_COMPUTED_STATUS, PublicPrivilegeStatus
from licensing_api.responses import Data, Paged, PageQuery, example, page_query

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix='/privilege-holders',
    dependencies=[public()],
    responses={
        429: {
            'model': ErrorResponse,
            'description': 'Too many requests from one address. The web firewall sends this, not the API.',
        }
    },
)

_SEARCH_PARAMETERS = frozenset(
    {'first_name', 'last_name', 'privilege_number', 'page', 'page_size', 'sort'}
)
_MAX_NAME_LENGTH = 100
# The form of a privilege number, as the database's next_privilege_number function issues
# them: PA, the state's code, and at least six digits, such as PA-OK-000123.
_PRIVILEGE_NUMBER_PATTERN = r'^[Pp][Aa]-[A-Za-z]{2}-\d{6,}$'


class StateRef(BaseModel):
    """A state by code and name, for a response that names a state without describing it."""

    model_config = ConfigDict(extra='forbid', json_schema_extra=example(code='OK', name='Oklahoma'))

    code: str
    name: str


_EXAMPLE_KANSAS = StateRef(code='KS', name='Kansas')
_EXAMPLE_OKLAHOMA = StateRef(code='OK', name='Oklahoma')
_PRIVILEGE_EXAMPLE: dict[str, Any] = {
    'state': _EXAMPLE_OKLAHOMA,
    'number': 'PA-OK-000123',
    'status': PublicPrivilegeStatus.ACTIVE,
    'issued_on': date(2026, 11, 2),
    'expires_on': date(2027, 12, 31),
}


class PublicPrivilege(BaseModel):
    """A privilege as the public sees it: no reason for its status, and nothing about discipline.

    ``expires_on`` is None unless the privilege is active: a date still ahead beside
    ``inactive`` would show the privilege was ended early.
    """

    model_config = ConfigDict(extra='forbid', json_schema_extra=example(**_PRIVILEGE_EXAMPLE))

    state: StateRef
    number: str
    status: PublicPrivilegeStatus
    issued_on: date
    expires_on: date | None


_EXAMPLE_PRIVILEGE = PublicPrivilege(**_PRIVILEGE_EXAMPLE)
_HOLDER_EXAMPLE: dict[str, Any] = {
    'id': UUID('5f0c2d6e-8a41-4b7c-9d13-6e2f4a8b1c90'),
    'first_name': 'Pat',
    'last_name': 'Morgan',
    'name_suffix': None,
    'state_of_qualifying_license': _EXAMPLE_KANSAS,
}


class PrivilegeHolderSummary(BaseModel):
    """A PA who holds a privilege, and the states they hold one in."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(**_HOLDER_EXAMPLE, privilege_states=[_EXAMPLE_OKLAHOMA]),
    )

    id: UUID
    first_name: str
    last_name: str
    name_suffix: str | None
    state_of_qualifying_license: StateRef
    privilege_states: list[StateRef]


class PrivilegeHolder(BaseModel):
    """A PA who holds a privilege, and each privilege with its status and dates."""

    model_config = ConfigDict(
        extra='forbid',
        json_schema_extra=example(**_HOLDER_EXAMPLE, privileges=[_EXAMPLE_PRIVILEGE]),
    )

    id: UUID
    first_name: str
    last_name: str
    name_suffix: str | None
    state_of_qualifying_license: StateRef
    privileges: list[PublicPrivilege]


async def _reject_unknown_parameters(request: Request) -> None:
    """Raise a 422 for any query parameter the search does not take, so that a misspelled filter is refused rather than ignored."""
    if unknown := sorted(set(request.query_params) - _SEARCH_PARAMETERS):
        raise AppError(
            422,
            ErrorCode.ValidationError,
            [f'query.{name}: unknown parameter' for name in unknown],
        )


def _build_holder_search(
    first_name: str | None, last_name: str | None, privilege_number: str | None
) -> tuple[str, SelectOfScalar[Practitioner]]:
    """Return which kind of search the parameters ask for, ``name`` or ``privilege_number``, and the query that runs it.

    The search takes both names together or a number alone, and anything else is a 422: a
    looser search would let a caller list every holder.
    """
    first, last = (first_name or '').strip(), (last_name or '').strip()
    if privilege_number and first_name is None and last_name is None:
        return 'privilege_number', select_privilege_holders_by_privilege_number(
            privilege_number.upper()
        )
    if first and last and privilege_number is None:
        return 'name', select_privilege_holders_by_name(first, last)
    raise AppError(
        422,
        ErrorCode.ValidationError,
        ['query: search by first_name and last_name together, or by privilege_number alone'],
    )


def _state_ref_fields(names: dict[str, str], code: str | None) -> dict[str, Any]:
    """Return a state's code and name as the fields of a ``StateRef``. ``names`` maps each state's code to its name."""
    return {'code': code, 'name': names.get(code) if code else None}


def _holder_fields(holder: Practitioner, names: dict[str, str]) -> dict[str, Any]:
    """Return the fields that ``PrivilegeHolderSummary`` and ``PrivilegeHolder`` share, from a practitioner.

    The models check that none is missing. None should be: ``select_privilege_holders`` returns
    only practitioners that have them all.
    """
    return {
        'id': holder.public_id,
        'first_name': holder.legal_first_name,
        'last_name': holder.legal_last_name,
        'name_suffix': holder.name_suffix,
        'state_of_qualifying_license': _state_ref_fields(
            names, holder.current_qualifying_license_state_code
        ),
    }


@router.get(
    '',
    name='Search privilege holders',
    description=(
        'PAs who hold a compact privilege, active or not. Search by `first_name` and `last_name` '
        'together, or by `privilege_number` alone. Names must match in full, ignoring case. '
        'No match is an empty list.'
    ),
    dependencies=[Depends(_reject_unknown_parameters)],
)
async def search_privilege_holders(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    query: Annotated[
        PageQuery, page_query('last_name', 'first_name', default_sort='last_name,first_name')
    ],
    # Each is optional only because the other search exists; _build_holder_search requires one whole search.
    first_name: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=_MAX_NAME_LENGTH,
            description='Required with `last_name`, unless searching by `privilege_number`',
        ),
    ] = None,
    last_name: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=_MAX_NAME_LENGTH,
            description='Required with `first_name`, unless searching by `privilege_number`',
        ),
    ] = None,
    privilege_number: Annotated[
        str | None,
        Query(
            pattern=_PRIVILEGE_NUMBER_PATTERN,
            description='For example `PA-OK-000123`. Not with a name',
        ),
    ] = None,
) -> Paged[PrivilegeHolderSummary]:
    """Return one page of the privilege holders a search matches. The log line records the kind of search and the number of results, never the names or number searched for."""
    mode, statement = _build_holder_search(first_name, last_name, privilege_number)
    found, total = await paginate(
        session, statement, query, HOLDER_SORT_COLUMNS, tiebreaker=HOLDER_TIEBREAKER_COLUMN
    )
    logger.info('public verification search', extra={'mode': mode, 'results': total})
    names = await get_state_names_by_code(session)
    held = await get_privilege_states_by_practitioner(session, found)
    return Paged(
        data=[
            PrivilegeHolderSummary.model_validate(
                {
                    **_holder_fields(holder, names),
                    'privilege_states': sorted(
                        (_state_ref_fields(names, code) for code in held[holder.id or 0]),
                        key=lambda state: state['name'],
                    ),
                }
            )
            for holder in found
        ],
        page=query.build_page(total),
    )


@router.get(
    '/{holder_id}',
    name='Get a privilege holder',
    description=(
        "A PA's compact privileges: the state, number, status, and issue date of each. A privilege "
        'that is not active shows as `expired` or `inactive`, with no reason and no `expires_on`.'
    ),
)
async def get_privilege_holder(
    holder_id: Annotated[UUID, Path(description='The `id` from a search result')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Data[PrivilegeHolder]:
    """Return one privilege holder and their privileges. A PA with no privilege gets the same 404 as an unknown ID."""
    holder = await get_privilege_holder_by_public_id(session, holder_id)
    if holder is None:
        raise AppError(404, ErrorCode.NotFound, ['No such privilege holder'])
    names = await get_state_names_by_code(session)
    time_zone = await get_reference_time_zone(session)
    privileges = [
        {
            'state': _state_ref_fields(names, privilege.remote_state_code),
            'number': privilege.privilege_number,
            'status': PUBLIC_STATUS_BY_COMPUTED_STATUS[status],
            'issued_on': compact_date_at(privilege.issued_at, time_zone),
            'expires_on': (
                privilege.expires_on
                if PUBLIC_STATUS_BY_COMPUTED_STATUS[status] is PublicPrivilegeStatus.ACTIVE
                else None
            ),
        }
        for privilege, status in await get_privileges_with_status(session, holder)
    ]
    return Data(
        data=PrivilegeHolder.model_validate(
            {
                **_holder_fields(holder, names),
                'privileges': sorted(privileges, key=lambda p: (p['state']['name'], p['number'])),
            }
        )
    )
