"""Every /api route declares who may call it (ADR-0009) and sits in a namespace whose rule it meets.

A namespace is a path prefix for one kind of caller, such as ``/api/me`` for whoever is signed in
or ``/api/states/{state_code}`` for a state's staff.
"""

from collections.abc import Callable, Sequence
from typing import Annotated, Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute, RouteContext, iter_route_contexts
from starlette.routing import BaseRoute

from licensing_api.__main__ import app
from licensing_api.permissions import Permission, RouteAccess, get_route_access, public, require
from licensing_api.repo.user import User
from licensing_api.routes import NAMESPACES

_HEALTH_ENDPOINT_PREFIX = '/api/health'

# Each namespace's rule: None when a route's declaration meets it, else what is wrong.
_NAMESPACE_RULES: dict[str, Callable[[RouteAccess], str | None]] = {
    '/me': lambda access: None if access.signed_in else 'must be signed in',
    '/public': lambda access: None if not access.signed_in else 'must be public()',
    '/states/{state_code}': lambda access: (
        None
        if access.signed_in and access.state_param == 'state_code'
        else "must declare state_param='state_code'"
    ),
    # A /commission route must require compact_admin itself. Requiring read_private would let
    # state staff in: these paths name no state, so the permission would be checked in the
    # caller's own state, where state staff hold it.
    '/commission': lambda access: (
        None if access.permission == Permission.COMPACT_ADMIN else 'must require compact_admin'
    ),
    '/admin': lambda access: (
        None if access.permission == Permission.SYSTEM_ADMIN else 'must require system_admin'
    ),
    # The route checks the sender's signature instead.
    '/webhooks': lambda access: None if not access.signed_in else 'must be public()',
}


def _get_api_routes(routes: Sequence[BaseRoute]) -> list[tuple[str, RouteContext]]:
    """Return the path and the route of every route among ``routes``, including those of nested routers, whose path starts with ``/api``."""
    return [
        (r.path, r)
        for r in iter_route_contexts(routes)
        if isinstance(r.original_route, APIRoute)
        and r.path is not None
        and r.path.startswith('/api')
    ]


def _get_namespace_of_path(path: str) -> str | None:
    """Return the namespace prefix that ``path`` is under, or None when it is under none."""
    for prefix in NAMESPACES:
        full = f'/api{prefix}'
        if path == full or path.startswith(f'{full}/'):
            return prefix
    return None


def _find_access_violations(routes: Sequence[BaseRoute]) -> list[str]:
    """Return one ``path: problem`` line for each /api route that declares no access or breaks its namespace's rule.

    The health routes need only declare their access: they are in no namespace.
    """
    found = []
    for path, route in _get_api_routes(routes):
        access = get_route_access(route)
        if access is None:
            found.append(f'{path}: declares neither require() nor public()')
        elif not path.startswith(_HEALTH_ENDPOINT_PREFIX):
            namespace = _get_namespace_of_path(path)
            problem = (
                'is in no namespace' if namespace is None else _NAMESPACE_RULES[namespace](access)
            )
            if problem is not None:
                found.append(f'{path}: {problem}')
    return found


def test_the_apps_api_routes_are_found():
    """Guards the tests below, which would pass if the search for routes found none."""
    assert _get_api_routes(app.routes) != []


def test_every_namespace_has_a_rule():
    assert set(_NAMESPACE_RULES) == set(NAMESPACES)


def test_every_api_route_meets_its_namespace_rule():
    assert _find_access_violations(app.routes) == []


def test_every_declared_state_param_is_a_parameter_of_its_routes_path():
    """The namespace rules check ``state_param`` only under /states/{state_code}.

    A route anywhere else that named a path parameter it does not have would have its
    permission checked against no state.
    """
    routes_naming_a_missing_parameter = []
    for path, route in _get_api_routes(app.routes):
        access = get_route_access(route)
        if (
            access is not None
            and access.state_param is not None
            and f'{{{access.state_param}}}' not in path
        ):
            routes_naming_a_missing_parameter.append(path)

    assert routes_naming_a_missing_parameter == []


def _build_app_with_one_route(
    prefix: str, *, caller_dependency: Any, router_dependencies: Sequence[Any]
) -> FastAPI:
    """Build an app with one GET route at ``/api{prefix}/thing``.

    ``caller_dependency`` is what ``require()`` returned, for a route that takes its caller, or
    None for a route that takes none. ``router_dependencies`` are set on the route's router, as
    ``public()`` is.
    """
    router = APIRouter(dependencies=router_dependencies)
    if caller_dependency is None:

        @router.get('/thing', name='Thing', description='A route under test')
        async def thing() -> None:
            return None
    else:

        @router.get('/thing', name='Thing', description='A route under test')
        async def thing_with_caller(caller: Annotated[User, caller_dependency]) -> None:
            return None

    test_app = FastAPI()
    test_app.include_router(router, prefix=f'/api{prefix}')
    return test_app


# The two tests below check _find_access_violations itself, on routes built to meet or break
# each rule, so that a mistake in it cannot let a real route through.
@pytest.mark.parametrize(
    ('prefix', 'caller_dependency', 'router_dependencies'),
    [
        pytest.param('/me', require(), [], id='me_signed_in'),
        pytest.param('/public', None, [public()], id='public_declared_public'),
        pytest.param(
            '/states/{state_code}',
            require(Permission.WRITE, state_param='state_code'),
            [],
            id='states_with_state_param',
        ),
        pytest.param(
            '/commission', require(Permission.COMPACT_ADMIN), [], id='commission_compact_admin'
        ),
        pytest.param('/admin', require(Permission.SYSTEM_ADMIN), [], id='admin_system_admin'),
        pytest.param('/health', None, [public()], id='health_declared_public'),
    ],
)
def test_a_route_that_meets_its_namespace_rule_has_no_violation(
    prefix, caller_dependency, router_dependencies
):
    test_app = _build_app_with_one_route(
        prefix, caller_dependency=caller_dependency, router_dependencies=router_dependencies
    )

    assert _find_access_violations(test_app.routes) == []


@pytest.mark.parametrize(
    ('prefix', 'caller_dependency', 'router_dependencies', 'violation'),
    [
        pytest.param(
            '/elsewhere',
            require(),
            [],
            '/api/elsewhere/thing: is in no namespace',
            id='outside_every_namespace',
        ),
        pytest.param(
            '/me', None, [public()], '/api/me/thing: must be signed in', id='me_declared_public'
        ),
        pytest.param(
            '/public', require(), [], '/api/public/thing: must be public()', id='public_signed_in'
        ),
        pytest.param(
            '/states/{state_code}',
            require(Permission.WRITE),
            [],
            "/api/states/{state_code}/thing: must declare state_param='state_code'",
            id='states_without_state_param',
        ),
        pytest.param(
            '/commission',
            require(Permission.READ_PRIVATE),
            [],
            '/api/commission/thing: must require compact_admin',
            id='commission_read_private',
        ),
        pytest.param(
            '/admin',
            require(Permission.COMPACT_ADMIN),
            [],
            '/api/admin/thing: must require system_admin',
            id='admin_compact_admin',
        ),
        pytest.param(
            '/me',
            None,
            [],
            '/api/me/thing: declares neither require() nor public()',
            id='no_declaration',
        ),
    ],
)
def test_a_route_that_breaks_its_namespace_rule_is_reported(
    prefix, caller_dependency, router_dependencies, violation
):
    test_app = _build_app_with_one_route(
        prefix, caller_dependency=caller_dependency, router_dependencies=router_dependencies
    )

    assert _find_access_violations(test_app.routes) == [violation]
