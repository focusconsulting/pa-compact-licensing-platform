"""The roles and permissions document matches ``ROLE_PERMISSIONS``, ``Permission``, and the routes.

The document is what a reader checks a role's access against, so these tests fail when a
permission or route changes without the document being updated.
"""

import re

from fastapi.routing import APIRoute, iter_route_contexts

from licensing_api.__main__ import app
from licensing_api.permissions import ROLE_PERMISSIONS, Permission, Role, get_route_access
from tests.permission_matrix import NAMESPACES, PERMISSION_MATRIX, ROLES_DOC_PATH


def _read_doc_table(heading: str) -> dict[str, list[str]]:
    """Return the table under ``## heading`` as a dict from the code name in each row's first column to the code names in its last."""
    section = ROLES_DOC_PATH.read_text().split(f'## {heading}\n')[1].split('\n## ')[0]
    rows = (line.split('|')[1:-1] for line in section.splitlines() if line.startswith('| `'))
    return {
        re.findall(r'`([a-z_]+)`', cells[0])[0]: re.findall(r'`([a-z_]+)`', cells[-1])
        for cells in rows
    }


def test_the_roles_doc_matches_role_permissions():
    documented = {role: set(held) for role, held in _read_doc_table('Roles').items()}
    assert documented == {
        role.value: {p.value for p in held} for role, held in ROLE_PERMISSIONS.items()
    }


def test_the_roles_doc_describes_every_permission():
    assert set(_read_doc_table('Permissions')) == {permission.value for permission in Permission}


def test_the_permission_matrix_covers_every_namespace_and_role():
    assert {row.namespace for row in PERMISSION_MATRIX} == set(NAMESPACES)
    assert all(set(row.cells) == set(Role) for row in PERMISSION_MATRIX)


def test_every_api_route_declares_what_the_matrix_lists_for_its_namespace():
    declared = {
        (row.namespace, p)
        for row in PERMISSION_MATRIX
        for p in row.declares
        if p in set(Permission) or p == 'public'
    } | {(row.namespace, None) for row in PERMISSION_MATRIX if row.declares == ('require',)}
    found = set()
    for route in iter_route_contexts(app.routes):
        path = route.path or ''
        if not isinstance(route.original_route, APIRoute) or path.startswith('/api/health'):
            continue
        namespace = next((n for n in NAMESPACES if path.startswith(f'/api{n}')), None)
        access = get_route_access(route)
        if namespace is None or access is None:
            continue
        found.add((namespace, 'public' if not access.signed_in else access.permission))

    # At least one route was found, so the comparison below is not of an empty set.
    assert found
    assert found <= declared
