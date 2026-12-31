"""Each role gets, from a route, the status its cell of the permission matrix says.

The permission matrix is the table in ``engineering/docs/roles-and-permissions.md`` that says
which role may call which routes. These tests build one route for each row, declaring the access
the row names, and call it as each role. They read the document so that it cannot say one thing
while require() and public() do another.
"""

from collections.abc import Generator
from dataclasses import dataclass

import pytest
from fastapi import APIRouter

from licensing_api.errors import ErrorCode
from licensing_api.permissions import COMMISSION_GRANTS_KEY, Permission, Role, public, require
from tests.docs.permission_matrix import PERMISSION_MATRIX, MatrixRow
from tests.factories import get_pool_for_role
from tests.permission_test_app import (
    ClientAndInsertUser,
    build_app_with_routers,
    build_forbidden_response_body,
    open_client_and_insert_user,
)


async def _answer_ok() -> dict[str, str]:
    return {'ok': 'yes'}


def _build_matrix_route_path(row: MatrixRow, state: str = 'KS') -> str:
    return f'/matrix/{row.index}' + (f'/states/{state}' if row.namespace == '/states' else '')


def _build_matrix_router() -> APIRouter:
    """Build one route for each row of the permission matrix, declaring the access the row names."""
    matrix = APIRouter()
    for row in PERMISSION_MATRIX:
        if row.declares == ('public',):
            dependencies = [public()]
        elif row.declares == ('require',):
            dependencies = [require()]
        else:
            state_param = 'state_code' if row.namespace == '/states' else None
            dependencies = [require(Permission(p), state_param=state_param) for p in row.declares]
        matrix.add_api_route(
            _build_matrix_route_path(row, '{state_code}'),
            _answer_ok,
            name=f'Matrix row {row.index}',
            description=row.family,
            dependencies=dependencies,
        )
    return matrix


@pytest.fixture
def client_and_insert_user(client, jwks) -> Generator[ClientAndInsertUser]:
    """A client for the matrix routes, and a function that inserts a user those routes can see."""
    app_with_matrix_routes = build_app_with_routers(_build_matrix_router())
    with open_client_and_insert_user(app_with_matrix_routes, jwks) as client_and_inserter:
        yield client_and_inserter


# The key each matrix case stores the caller's grants under: Kansas for the two state roles, and
# COMMISSION_GRANTS_KEY for the roles that work for no state (ADR-0021).
_GRANT_KEY_BY_ROLE = {
    Role.LICENSEE: COMMISSION_GRANTS_KEY,
    Role.STATE_STAFF: 'KS',
    Role.STATE_ADMIN: 'KS',
    Role.COMPACT_ADMIN: COMMISSION_GRANTS_KEY,
    Role.ADMIN: COMMISSION_GRANTS_KEY,
}

# Two of the texts a role's cell of the matrix can hold: the role may call the row's routes only
# when granted the row's permission, or may never call them. Any other text means the role may.
_CELL_ALLOWED_ONLY_WITH_THE_GRANT = 'grant'
_CELL_NEVER_ALLOWED = '—'


@dataclass(frozen=True)
class MatrixCase:
    """One role's cell in one row of the permission matrix: the grants the caller holds and the status the row's route must answer."""

    test_id: str
    row: MatrixRow
    role: Role
    permissions: dict[str, list[str]]
    expected_status: int


def _build_matrix_cases() -> list[MatrixCase]:
    """Return a case for each cell of the permission matrix, and two for a cell that says the role needs a grant: one with it and one without."""
    cases = []
    for row in PERMISSION_MATRIX:
        for role, cell in row.cells.items():
            label = f'{row.index}-{role}'
            permissions = [p for p in row.declares if p in set(Permission)]
            granted = {_GRANT_KEY_BY_ROLE[role]: permissions}
            if cell == _CELL_ALLOWED_ONLY_WITH_THE_GRANT:
                cases.append(MatrixCase(f'{label}-granted', row, role, granted, 200))
                cases.append(MatrixCase(f'{label}-not-granted', row, role, {}, 403))
            elif cell == _CELL_NEVER_ALLOWED:
                # Refused even holding every grant the row names.
                cases.append(MatrixCase(label, row, role, granted, 403))
            else:
                cases.append(MatrixCase(label, row, role, {}, 200))
    return cases


@pytest.mark.parametrize('case', _build_matrix_cases(), ids=lambda case: case.test_id)
def test_each_role_gets_the_status_its_cell_of_the_permission_matrix_says(
    client_and_insert_user, auth_header, case
):
    client, insert_user = client_and_insert_user
    state_code = 'KS' if case.role in (Role.STATE_STAFF, Role.STATE_ADMIN) else None
    insert_user(
        'caller@example.com', role=case.role, state_code=state_code, permissions=case.permissions
    )
    headers = auth_header('caller@example.com', get_pool_for_role(case.role))

    response = client.get(_build_matrix_route_path(case.row), headers=headers)
    if case.expected_status == 200:
        assert (response.status_code, response.json()) == (200, {'ok': 'yes'})
    else:
        # The message differs with the check that refused the caller. tests/test_permissions.py
        # asserts each message; this test asserts that the refusal is a 403 FORBIDDEN and nothing else.
        assert (response.status_code, set(response.json()), response.json()['code']) == (
            403,
            {'code', 'details'},
            ErrorCode.Forbidden,
        )
    if case.row.namespace == '/states':
        # No case gives the caller a grant in MO, so every role is refused there.
        response_in_mo = client.get(_build_matrix_route_path(case.row, 'MO'), headers=headers)
        assert (response_in_mo.status_code, response_in_mo.json()) == (
            403,
            build_forbidden_response_body('You have no access to MO'),
        )


def test_each_public_row_of_the_permission_matrix_returns_200_without_a_token(
    client_and_insert_user,
):
    client, _ = client_and_insert_user

    for row in PERMISSION_MATRIX:
        if row.declares == ('public',):
            response = client.get(_build_matrix_route_path(row))
            assert (response.status_code, response.json()) == (200, {'ok': 'yes'})
