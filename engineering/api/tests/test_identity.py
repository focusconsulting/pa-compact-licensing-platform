"""Cognito calls for staff accounts, against botocore's stubbed client: what each answer leads to."""

import logging

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from licensing_api.identity import create_identity_provider
from tests.conftest import TEST_SETTINGS

_EMAIL = 'jo@ks.example'
_POOL = TEST_SETTINGS.cognito_user_pool_id
_USER = {'UserPoolId': _POOL, 'Username': _EMAIL}
_CREATE = {
    **_USER,
    'UserAttributes': [
        {'Name': 'email', 'Value': _EMAIL},
        {'Name': 'email_verified', 'Value': 'true'},
    ],
    'DesiredDeliveryMediums': ['EMAIL'],
}
_RESEND = {**_USER, 'MessageAction': 'RESEND', 'DesiredDeliveryMediums': ['EMAIL']}


def _existing(status: str) -> dict:
    return {'Username': _EMAIL, 'UserStatus': status}


async def test_a_new_user_is_created_with_a_verified_email_and_invited_by_email(caplog):
    identity = create_identity_provider(TEST_SETTINGS)

    with Stubber(identity._client) as stubber, caplog.at_level(logging.INFO, 'licensing_api'):
        stubber.add_response('admin_create_user', {}, _CREATE)
        await identity.invite(_EMAIL)
        stubber.assert_no_pending_responses()

    record = caplog.records[-1]
    assert (record.__dict__['operation'], record.__dict__['outcome']) == ('admin_create_user', 'ok')
    assert isinstance(record.__dict__['duration_ms'], int)


async def test_a_user_who_has_not_yet_signed_in_is_sent_the_invitation_again():
    identity = create_identity_provider(TEST_SETTINGS)

    with Stubber(identity._client) as stubber:
        stubber.add_client_error(
            'admin_create_user', 'UsernameExistsException', expected_params=_CREATE
        )
        stubber.add_response('admin_get_user', _existing('FORCE_CHANGE_PASSWORD'), _USER)
        stubber.add_response('admin_create_user', {}, _RESEND)
        await identity.invite(_EMAIL)
        stubber.assert_no_pending_responses()


async def test_a_user_who_has_signed_in_is_not_invited_again():
    identity = create_identity_provider(TEST_SETTINGS)

    with Stubber(identity._client) as stubber:
        stubber.add_client_error('admin_create_user', 'UsernameExistsException')
        stubber.add_response('admin_get_user', _existing('CONFIRMED'), _USER)
        await identity.invite(_EMAIL)
        stubber.assert_no_pending_responses()


async def test_any_other_refusal_to_create_fails_the_invitation(caplog):
    identity = create_identity_provider(TEST_SETTINGS)

    with (
        Stubber(identity._client) as stubber,
        caplog.at_level(logging.INFO, 'licensing_api'),
        pytest.raises(ClientError),
    ):
        stubber.add_client_error('admin_create_user', 'AccessDeniedException')
        await identity.invite(_EMAIL)

    record = caplog.records[-1]
    assert (record.__dict__['outcome'], record.__dict__['error_code']) == (
        'error',
        'AccessDeniedException',
    )


async def test_removing_an_authenticator_deletes_the_users_totp_device():
    identity = create_identity_provider(TEST_SETTINGS)

    with Stubber(identity._client) as stubber:
        stubber.add_response('admin_delete_software_token', {}, _USER)
        await identity.remove_authenticator(_EMAIL)
        stubber.assert_no_pending_responses()


async def test_a_user_with_no_authenticator_already_has_none_to_remove():
    identity = create_identity_provider(TEST_SETTINGS)

    with Stubber(identity._client) as stubber:
        stubber.add_client_error('admin_delete_software_token', 'ResourceNotFoundException')
        await identity.remove_authenticator(_EMAIL)


async def test_any_other_refusal_to_remove_an_authenticator_fails_the_reset():
    identity = create_identity_provider(TEST_SETTINGS)

    with Stubber(identity._client) as stubber, pytest.raises(ClientError):
        stubber.add_client_error('admin_delete_software_token', 'UserNotFoundException')
        await identity.remove_authenticator(_EMAIL)
