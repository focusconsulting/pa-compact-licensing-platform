"""The URL prefixes every ``/api`` route lives under, one for each kind of caller, such as ``/me`` for a PA.

A module in this package defines its routes with no prefix. This file gives each router the
prefix of the people who call it. ``engineering/docs/roles-and-permissions.md`` lists who may
call the routes under each prefix, and ``tests/test_route_access.py`` fails when a route
does not follow that rule.
"""

from collections.abc import Mapping, Sequence

from fastapi import APIRouter

from licensing_api.errors import ErrorResponse
from licensing_api.routes import (
    application,
    application_review,
    application_review_actions,
    audit,
    catalogue,
    commission_settings,
    dashboard,
    document,
    email_change,
    health,
    payment,
    practitioner,
    privilege_request,
    profile,
    public_verification,
    qualifying_license,
    staff,
    state_settings,
    status,
    user,
)

NAMESPACES: Mapping[str, Sequence[APIRouter]] = {
    # A PA's own record, and the signed-in user's own account.
    '/me': [
        user.router,
        document.me,
        application.me,
        profile.me,
        email_change.me,
        dashboard.me,
        payment.me,
        payment.transactions,
        privilege_request.me,
    ],
    # Anyone, signed in or not: verification and published configuration.
    '/public': [catalogue.router, public_verification.router],
    # One state's staff, acting in the state named by the path.
    '/states/{state_code}': [
        application_review.states,
        application_review_actions.states,
        practitioner.states,
        qualifying_license.states,
        document.states,
        staff.states,
        state_settings.states,
    ],
    # Commission staff, across every state.
    '/commission': [
        audit.router,
        document.commission,
        staff.commission,
        staff.commission_users,
        commission_settings.router,
    ],
    # The system operator.
    '/admin': [status.router, staff.admin],
    # Other services that call the API, each checked by its own signature rather than a sign-in.
    '/webhooks': [payment.webhooks],
}

# A 422 carries ErrorResponse (errors.validation_error_handler), not FastAPI's default body.
api = APIRouter(prefix='/api', responses={422: {'model': ErrorResponse}})
# To serve the health routes outside /api, include health.router on the app directly and update
# the health check paths in engineering/infrastructure/iac/components/app/opentofu/ecs.tf.
api.include_router(health.router)
for prefix, routers in NAMESPACES.items():
    for router in routers:
        api.include_router(router, prefix=prefix, tags=[prefix.split('/')[1]])
