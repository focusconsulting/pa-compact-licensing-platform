"""Cognito calls for sign-in accounts, against botocore's stubbed client: what each answer leads to.

The stubber fails a call that is not the next one it was told to expect, or that is not made
with the parameters given for it.
"""

import logging

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from licensing_api.config import UserPool
from licensing_api.identity import create_identity_provider
from tests.conftest import TEST_SETTINGS

_STAFF_EMAIL = 'jo@ks.example'
_USER_PARAMS = {'UserPoolId': TEST_SETTINGS.cognito_user_pool_id, 'Username': _STAFF_EMAIL}
_CREATE_USER_PARAMS = {
    **_USER_PARAMS,
    'UserAttributes': [
        {'Name': 'email', 'Value': _STAFF_EMAIL},
        {'Name': 'email_verified', 'Value': 'true'},
    ],
    'DesiredDeliveryMediums': ['EMAIL'],
}
_RESEND_INVITATION_PARAMS = {
    **_USER_PARAMS,
    'MessageAction': 'RESEND',
    'DesiredDeliveryMediums': ['EMAIL'],
}
# Cognito's status for a user who still has the temporary password it emailed them, and for one
# who has signed in and chosen their own.
_NEVER_SIGNED_IN_STATUS = 'FORCE_CHANGE_PASSWORD'
_SIGNED_IN_STATUS = 'CONFIRMED'


def _get_user_response(user_status: str) -> dict[str, str]:
    return {'Username': _STAFF_EMAIL, 'UserStatus': user_status}


async def test_invite_user_creates_the_user_with_a_verified_email_and_an_emailed_invitation():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber:
        stubber.add_response('admin_create_user', {}, _CREATE_USER_PARAMS)
        await identity.invite_user(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_a_cognito_call_is_logged_with_its_operation_outcome_and_duration(caplog):
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber, caplog.at_level(logging.INFO, 'licensing_api'):
        stubber.add_response('admin_create_user', {}, _CREATE_USER_PARAMS)
        await identity.invite_user(_STAFF_EMAIL)

    (record,) = caplog.records
    assert (record.__dict__['operation'], record.__dict__['outcome']) == ('admin_create_user', 'ok')
    assert isinstance(record.__dict__['duration_ms'], int)


async def test_invite_user_resends_the_invitation_to_an_existing_user_who_has_never_signed_in():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber:
        stubber.add_client_error(
            'admin_create_user', 'UsernameExistsException', expected_params=_CREATE_USER_PARAMS
        )
        stubber.add_response(
            'admin_get_user', _get_user_response(_NEVER_SIGNED_IN_STATUS), _USER_PARAMS
        )
        stubber.add_response('admin_create_user', {}, _RESEND_INVITATION_PARAMS)
        await identity.invite_user(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_invite_user_makes_no_further_call_for_an_existing_user_who_has_signed_in():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber:
        stubber.add_client_error(
            'admin_create_user', 'UsernameExistsException', expected_params=_CREATE_USER_PARAMS
        )
        stubber.add_response('admin_get_user', _get_user_response(_SIGNED_IN_STATUS), _USER_PARAMS)
        # A third call would fail here, because the stubber has no answer left to give.
        await identity.invite_user(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_invite_user_raises_when_cognito_refuses_for_any_reason_but_an_existing_user():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber, pytest.raises(ClientError) as raised:
        stubber.add_client_error('admin_create_user', 'AccessDeniedException')
        await identity.invite_user(_STAFF_EMAIL)

    assert raised.value.response.get('Error', {}).get('Code') == 'AccessDeniedException'


async def test_a_cognito_call_that_is_refused_is_logged_with_cognitos_error_code(caplog):
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with (
        Stubber(identity._client) as stubber,
        caplog.at_level(logging.INFO, 'licensing_api'),
        pytest.raises(ClientError),
    ):
        stubber.add_client_error('admin_create_user', 'AccessDeniedException')
        await identity.invite_user(_STAFF_EMAIL)

    (record,) = caplog.records
    assert (
        record.__dict__['operation'],
        record.__dict__['outcome'],
        record.__dict__['error_code'],
    ) == ('admin_create_user', 'error', 'AccessDeniedException')


async def test_remove_authenticator_deletes_the_users_totp_device_in_cognito():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber:
        stubber.add_response('admin_delete_software_token', {}, _USER_PARAMS)
        await identity.remove_authenticator(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_remove_authenticator_does_not_raise_for_a_user_who_has_no_authenticator():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber:
        # Cognito's answer when the user has no authenticator to delete.
        stubber.add_client_error(
            'admin_delete_software_token', 'ResourceNotFoundException', expected_params=_USER_PARAMS
        )
        await identity.remove_authenticator(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


async def test_remove_authenticator_raises_when_cognito_refuses_for_any_other_reason():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.STAFF)

    with Stubber(identity._client) as stubber, pytest.raises(ClientError) as raised:
        stubber.add_client_error('admin_delete_software_token', 'UserNotFoundException')
        await identity.remove_authenticator(_STAFF_EMAIL)

    assert raised.value.response.get('Error', {}).get('Code') == 'UserNotFoundException'


async def test_a_pa_pool_provider_removes_the_authenticator_in_the_pa_pool():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.PA)
    pa_user_params = {'UserPoolId': TEST_SETTINGS.cognito_pa_user_pool_id, 'Username': _STAFF_EMAIL}

    with Stubber(identity._client) as stubber:
        stubber.add_response('admin_delete_software_token', {}, pa_user_params)
        await identity.remove_authenticator(_STAFF_EMAIL)
        stubber.assert_no_pending_responses()


_PA_EMAIL_PARAMS = {
    'UserPoolId': TEST_SETTINGS.cognito_pa_user_pool_id,
    'Username': 'pat@pa.example',
}
_CHANGE_EMAIL_PARAMS = {
    **_PA_EMAIL_PARAMS,
    'UserAttributes': [
        {'Name': 'email', 'Value': 'pat.new@pa.example'},
        {'Name': 'email_verified', 'Value': 'true'},
    ],
}
_NEW_EMAIL_USER_PARAMS = {
    'UserPoolId': TEST_SETTINGS.cognito_pa_user_pool_id,
    'Username': 'pat.new@pa.example',
}


async def test_change_email_sets_the_new_email_as_verified_on_the_user_found_by_the_old_one():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.PA)

    with Stubber(identity._client) as stubber:
        stubber.add_response('admin_update_user_attributes', {}, _CHANGE_EMAIL_PARAMS)
        await identity.change_email('pat@pa.example', 'pat.new@pa.example')
        stubber.assert_no_pending_responses()


async def test_change_email_does_nothing_more_when_the_user_already_has_the_new_email():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.PA)

    with Stubber(identity._client) as stubber:
        stubber.add_client_error(
            'admin_update_user_attributes',
            'UserNotFoundException',
            expected_params=_CHANGE_EMAIL_PARAMS,
        )
        stubber.add_response(
            'admin_get_user', {'Username': 'pat.new@pa.example'}, _NEW_EMAIL_USER_PARAMS
        )
        await identity.change_email('pat@pa.example', 'pat.new@pa.example')
        stubber.assert_no_pending_responses()


async def test_change_email_raises_when_no_user_has_the_old_email_or_the_new_one():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.PA)

    with Stubber(identity._client) as stubber, pytest.raises(ClientError) as raised:
        stubber.add_client_error('admin_update_user_attributes', 'UserNotFoundException')
        stubber.add_client_error('admin_get_user', 'UserNotFoundException')
        await identity.change_email('pat@pa.example', 'pat.new@pa.example')

    assert raised.value.response.get('Error', {}).get('Code') == 'UserNotFoundException'


async def test_change_email_raises_when_cognito_refuses_because_the_new_email_is_in_use():
    identity = create_identity_provider(TEST_SETTINGS, UserPool.PA)

    with Stubber(identity._client) as stubber, pytest.raises(ClientError) as raised:
        stubber.add_client_error('admin_update_user_attributes', 'AliasExistsException')
        await identity.change_email('pat@pa.example', 'pat.new@pa.example')

    assert raised.value.response.get('Error', {}).get('Code') == 'AliasExistsException'
