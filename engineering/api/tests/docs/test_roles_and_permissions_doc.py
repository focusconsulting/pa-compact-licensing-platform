"""The roles and permissions document matches ``ROLE_PERMISSIONS``, ``Permission``, and the routes.

The document is what a reader checks a role's access against, so these tests fail when a
permission or route changes without the document being updated.
"""

import re

from fastapi.routing import APIRoute, iter_route_contexts

from licensing_api.__main__ import app
from licensing_api.permissions import ROLE_PERMISSIONS, Permission, Role, get_route_access
from tests.docs.permission_matrix import NAMESPACES, PERMISSION_MATRIX, ROLES_DOC_PATH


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


def _get_access_the_matrix_lists_by_namespace() -> set[tuple[str, str | None]]:
    """Return each pair of a namespace and an access the matrix lists for it.

    The access is a permission, ``'public'``, or None for a row that needs only a signed-in caller.
    """
    listed: set[tuple[str, str | None]] = set()
    for row in PERMISSION_MATRIX:
        if row.declares == ('require',):
            listed.add((row.namespace, None))
        listed.update(
            (row.namespace, name)
            for name in row.declares
            if name in set(Permission) or name == 'public'
        )
    return listed


def _get_namespace_of_api_path(path: str) -> str | None:
    """Return the matrix namespace ``path`` is under, or None for a path under none of them."""
    return next((n for n in NAMESPACES if path.startswith(f'/api{n}')), None)


def _get_access_the_api_routes_declare_by_namespace() -> set[tuple[str, str | None]]:
    """Return each pair of a namespace and an access that a route of the API declares, in the form ``_get_access_the_matrix_lists_by_namespace`` returns.

    The health routes and routes under no namespace are left out: the matrix does not list them.
    """
    declared: set[tuple[str, str | None]] = set()
    for route in iter_route_contexts(app.routes):
        path = route.path or ''
        if not isinstance(route.original_route, APIRoute) or path.startswith('/api/health'):
            continue
        namespace = _get_namespace_of_api_path(path)
        access = get_route_access(route)
        if namespace is not None and access is not None:
            declared.add((namespace, access.permission if access.signed_in else 'public'))
    return declared


def test_every_api_route_declares_an_access_the_matrix_lists_for_its_namespace():
    declared_by_routes = _get_access_the_api_routes_declare_by_namespace()

    # At least one route was found, so the comparison below is not of an empty set.
    assert declared_by_routes
    assert declared_by_routes <= _get_access_the_matrix_lists_by_namespace()
