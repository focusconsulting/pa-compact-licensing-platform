"""Cognito calls for sign-in accounts, against botocore's stubbed client: what each answer leads to.

The stubber fails a call that is not the next one it was told to expect, or that is not made
with the parameters given for it.

Staff and PAs sign in to separate Cognito user pools, the staff pool and the PA pool. An
``IdentityProvider`` works in one of them.
"""

import logging

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from licensing_api.config import UserPool
from licensing_api.identity import IdentityProvider, create_identity_provider
from tests.conftest import TEST_SETTINGS

_STAFF_EMAIL = 'jo@ks.example'
_PA_EMAIL = 'pat@pa.example'
_STAFF_POOL_USER_PARAMS = {
    'UserPoolId': TEST_SETTINGS.cognito_user_pool_id,
    'Username': _STAFF_EMAIL,
}
_CREATE_STAFF_POOL_USER_PARAMS = {
    **_STAFF_POOL_USER_PARAMS,
    'UserAttributes': [
        {'Name': 'email', 'Value': _STAFF_EMAIL},
        {'Name': 'email_verified', 'Value': 'true'},
    ],
    'DesiredDeliveryMediums': ['EMAIL'],
}
_RESEND_INVITATION_PARAMS = {
    **_STAFF_POOL_USER_PARAMS,
    'MessageAction': 'RESEND',
    'DesiredDeliveryMediums': ['EMAIL'],
}
# Cognito's status for a user who still has the temporary password it emailed them, and for one
# who has signed in and chosen their own.
_NEVER_SIGNED_IN_STATUS = 'FORCE_CHANGE_PASSWORD'
_SIGNED_IN_STATUS = 'CONFIRMED'


def _build_admin_get_user_response(user_status: str) -> dict[str, str]:
    """Return Cognito's answer to ``admin_get_user`` for the staff member, with ``user_status`` as their status."""
    return {'Username': _STAFF_EMAIL, 'UserStatus': user_status}


@pytest.fixture
def staff_pool_identity() -> IdentityProvider:
    """Returns an ``IdentityProvider`` for the staff user pool."""
    return create_identity_provider(TEST_SETTINGS, UserPool.STAFF)


@pytest.fixture
def pa_pool_identity() -> IdentityProvider:
    """Returns an ``IdentityProvider`` for the PA user pool."""
    return create_identity_provider(TEST_SETTINGS, UserPool.PA)


async def test_invite_user_creates_the_user_with_a_verified_email_and_an_emailed_invitation(
    staff_pool_identity,
):
    with Stubber(staff_pool_identity._client) as stubber:
        stubber.add_response('admin_create_user', {}, _CREATE_STAFF_POOL_USER_PARAMS)
        await staff_pool_identity.invite_user(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_a_cognito_call_is_logged_with_its_operation_outcome_and_duration(
    staff_pool_identity, caplog
):
    with (
        Stubber(staff_pool_identity._client) as stubber,
        caplog.at_level(logging.INFO, 'licensing_api'),
    ):
        stubber.add_response('admin_create_user', {}, _CREATE_STAFF_POOL_USER_PARAMS)
        await staff_pool_identity.invite_user(_STAFF_EMAIL)

    (record,) = caplog.records
    assert (record.__dict__['operation'], record.__dict__['outcome']) == ('admin_create_user', 'ok')
    assert isinstance(record.__dict__['duration_ms'], int)


async def test_invite_user_resends_the_invitation_to_an_existing_user_who_has_never_signed_in(
    staff_pool_identity,
):
    with Stubber(staff_pool_identity._client) as stubber:
        stubber.add_client_error(
            'admin_create_user',
            'UsernameExistsException',
            expected_params=_CREATE_STAFF_POOL_USER_PARAMS,
        )
        stubber.add_response(
            'admin_get_user',
            _build_admin_get_user_response(_NEVER_SIGNED_IN_STATUS),
            _STAFF_POOL_USER_PARAMS,
        )
        stubber.add_response('admin_create_user', {}, _RESEND_INVITATION_PARAMS)
        await staff_pool_identity.invite_user(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_invite_user_makes_no_further_call_for_an_existing_user_who_has_signed_in(
    staff_pool_identity,
):
    with Stubber(staff_pool_identity._client) as stubber:
        stubber.add_client_error(
            'admin_create_user',
            'UsernameExistsException',
            expected_params=_CREATE_STAFF_POOL_USER_PARAMS,
        )
        stubber.add_response(
            'admin_get_user',
            _build_admin_get_user_response(_SIGNED_IN_STATUS),
            _STAFF_POOL_USER_PARAMS,
        )
        # A third call would fail here, because the stubber has no answer left to give.
        await staff_pool_identity.invite_user(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_invite_user_raises_when_cognito_refuses_for_any_reason_but_an_existing_user(
    staff_pool_identity,
):
    with Stubber(staff_pool_identity._client) as stubber, pytest.raises(ClientError) as raised:
        stubber.add_client_error('admin_create_user', 'AccessDeniedException')
        await staff_pool_identity.invite_user(_STAFF_EMAIL)

    assert raised.value.response.get('Error', {}).get('Code') == 'AccessDeniedException'


async def test_a_cognito_call_that_is_refused_is_logged_with_cognitos_error_code(
    staff_pool_identity, caplog
):
    with (
        Stubber(staff_pool_identity._client) as stubber,
        caplog.at_level(logging.INFO, 'licensing_api'),
        pytest.raises(ClientError),
    ):
        stubber.add_client_error('admin_create_user', 'AccessDeniedException')
        await staff_pool_identity.invite_user(_STAFF_EMAIL)

    (record,) = caplog.records
    assert (
        record.__dict__['operation'],
        record.__dict__['outcome'],
        record.__dict__['error_code'],
    ) == ('admin_create_user', 'error', 'AccessDeniedException')


async def test_remove_authenticator_deletes_the_users_authenticator_in_cognito(staff_pool_identity):
    with Stubber(staff_pool_identity._client) as stubber:
        stubber.add_response('admin_delete_software_token', {}, _STAFF_POOL_USER_PARAMS)
        await staff_pool_identity.remove_authenticator(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_remove_authenticator_does_not_raise_for_a_user_who_has_no_authenticator(
    staff_pool_identity,
):
    with Stubber(staff_pool_identity._client) as stubber:
        # Cognito's answer when the user has no authenticator to delete.
        stubber.add_client_error(
            'admin_delete_software_token',
            'ResourceNotFoundException',
            expected_params=_STAFF_POOL_USER_PARAMS,
        )
        await staff_pool_identity.remove_authenticator(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_remove_authenticator_raises_when_cognito_refuses_for_any_other_reason(
    staff_pool_identity,
):
    with Stubber(staff_pool_identity._client) as stubber, pytest.raises(ClientError) as raised:
        stubber.add_client_error('admin_delete_software_token', 'UserNotFoundException')
        await staff_pool_identity.remove_authenticator(_STAFF_EMAIL)

    assert raised.value.response.get('Error', {}).get('Code') == 'UserNotFoundException'


async def test_a_pa_pool_provider_removes_the_authenticator_in_the_pa_pool(pa_pool_identity):
    pa_pool_user_params = {
        'UserPoolId': TEST_SETTINGS.cognito_pa_user_pool_id,
        'Username': _PA_EMAIL,
    }

    with Stubber(pa_pool_identity._client) as stubber:
        stubber.add_response('admin_delete_software_token', {}, pa_pool_user_params)
        await pa_pool_identity.remove_authenticator(_PA_EMAIL)
        stubber.assert_no_pending_responses()
