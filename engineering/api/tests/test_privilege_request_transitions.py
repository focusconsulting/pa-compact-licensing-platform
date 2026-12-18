"""Moving a privilege request between statuses: only the moves PRIVILEGE_REQUEST_TRANSITIONS lists."""

import pytest

from licensing_api.context import ChangeContext
from licensing_api.repo.application_transition import InvalidTransitionError
from licensing_api.repo.domain_event import EventType
from licensing_api.repo.privilege_request import PrivilegeRequestStatus
from licensing_api.repo.privilege_request_transition import move_privilege_request_to_status
from tests.factories import (
    get_system_user_id,
    make_eligible_application,
    make_practitioner,
    make_submitted_request,
)


async def test_moving_a_submitted_request_back_to_awaiting_payment_raises_invalid_transition(
    db_session,
):
    application = await make_eligible_application(db_session, await make_practitioner(db_session))
    request = await make_submitted_request(db_session, application)
    ctx = ChangeContext(await get_system_user_id(db_session), 'req-move')

    with pytest.raises(InvalidTransitionError, match='submitted cannot become pending_payment'):
        await move_privilege_request_to_status(
            db_session,
            ctx,
            request,
            PrivilegeRequestStatus.PENDING_PAYMENT,
            EventType.PRIVILEGE_REQUESTED,
        )

    assert request.status == PrivilegeRequestStatus.SUBMITTED
