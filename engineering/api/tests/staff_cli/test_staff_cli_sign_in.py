"""Signing the tool's user in to Cognito, with Cognito's answers given by botocore's Stubber.

The tool signs in one of two ways. A deployed app client uses SRP (Secure Remote Password), which
proves the password to Cognito without sending it. The Cognito mock takes the password itself.
"""

import base64
import re
from collections.abc import Iterator
from typing import Literal

import boto3
import pytest
from botocore.stub import ANY, Stubber

from staff_cli import sign_in as sign_in_module
from staff_cli.settings import Settings
from staff_cli.sign_in import (
    _SET_UP_IN_WEB_APP_MESSAGE,
    SignInError,
    _create_cognito_client,
    sign_in,
)

_USER_POOL_ID = 'us-east-1_testpool'
_APP_CLIENT_ID = 'test-client-id'
_SIGNED_IN_RESPONSE = {'AuthenticationResult': {'IdToken': 'id-token'}}
_CHALLENGE_SESSION = 'a-session-from-cognito-0123456789'
_COGNITO_USER_ID = '6f1c2b0e-8d4a-4c3e-9b7a-2f5d1e0c9a84'
# The tool trims the email typed at the prompt and puts it in small letters before sending it.
_EMAIL_AS_TYPED = ' Ops@Example.com '
_EMAIL_SENT_TO_COGNITO = 'ops@example.com'
_PASSWORD_AS_TYPED = 'typed-at-the-prompt'
_AUTHENTICATOR_CODE_AS_TYPED = '123456'


def _build_settings_for_auth_flow(
    flow: Literal['USER_SRP_AUTH', 'USER_PASSWORD_AUTH'],
) -> Settings:
    return Settings(
        cognito_user_pool_id=_USER_POOL_ID,
        cognito_client_id=_APP_CLIENT_ID,
        cognito_auth_flow=flow,
    )


@pytest.fixture
def stubbed_cognito_client() -> Iterator[tuple[object, Stubber]]:
    """Yield a Cognito client and the stubber that answers its calls, and fail the test if an expected call was not made.

    Sign-in calls carry no AWS signature, so the client needs no AWS credentials.
    """
    client = boto3.client('cognito-idp', region_name='us-east-1')
    with Stubber(client) as stubber:
        yield client, stubber
        stubber.assert_no_pending_responses()


@pytest.fixture(autouse=True)
def typed_answers(monkeypatch) -> list[str]:
    """Answer the tool's prompts as its user would, and return the answers not yet used.

    The answers are, in order, ``_EMAIL_AS_TYPED`` and ``_AUTHENTICATOR_CODE_AS_TYPED``. The
    password prompt gets ``_PASSWORD_AS_TYPED``.
    """
    answers = [_EMAIL_AS_TYPED, _AUTHENTICATOR_CODE_AS_TYPED]
    monkeypatch.setattr('builtins.input', lambda prompt: answers.pop(0))
    monkeypatch.setattr(sign_in_module, 'getpass', lambda: _PASSWORD_AS_TYPED)
    return answers


def _expect_password_sign_in(stubber: Stubber, response: dict) -> None:
    """Expect a sign-in that sends the email and password typed, and answer it with ``response``."""
    stubber.add_response(
        'initiate_auth',
        response,
        {
            'AuthFlow': 'USER_PASSWORD_AUTH',
            'ClientId': _APP_CLIENT_ID,
            'AuthParameters': {
                'USERNAME': _EMAIL_SENT_TO_COGNITO,
                'PASSWORD': _PASSWORD_AS_TYPED,
            },
        },
    )


def _expect_authenticator_code(stubber: Stubber, username: str) -> None:
    """Expect the authenticator code typed, sent for ``username``, and answer it as signed in."""
    stubber.add_response(
        'respond_to_auth_challenge',
        _SIGNED_IN_RESPONSE,
        {
            'ClientId': _APP_CLIENT_ID,
            'ChallengeName': 'SOFTWARE_TOKEN_MFA',
            'Session': _CHALLENGE_SESSION,
            'ChallengeResponses': {
                'USERNAME': username,
                'SOFTWARE_TOKEN_MFA_CODE': _AUTHENTICATOR_CODE_AS_TYPED,
            },
        },
    )


def test_password_sign_in_without_an_authenticator_returns_the_id_token(stubbed_cognito_client):
    client, stubber = stubbed_cognito_client
    _expect_password_sign_in(stubber, _SIGNED_IN_RESPONSE)

    assert sign_in(_build_settings_for_auth_flow('USER_PASSWORD_AUTH'), client) == 'id-token'


def test_password_sign_in_answers_the_authenticator_code_for_the_email_typed(
    stubbed_cognito_client, typed_answers
):
    client, stubber = stubbed_cognito_client
    _expect_password_sign_in(
        stubber, {'ChallengeName': 'SOFTWARE_TOKEN_MFA', 'Session': _CHALLENGE_SESSION}
    )
    _expect_authenticator_code(stubber, _EMAIL_SENT_TO_COGNITO)

    assert sign_in(_build_settings_for_auth_flow('USER_PASSWORD_AUTH'), client) == 'id-token'
    assert typed_answers == []


def _expect_srp_password_check(stubber: Stubber, response: dict) -> None:
    """Expect an SRP sign-in: Cognito challenges the tool to prove the password, and answers the proof with ``response``."""
    stubber.add_response(
        'initiate_auth',
        {
            'ChallengeName': 'PASSWORD_VERIFIER',
            'ChallengeParameters': {
                'USER_ID_FOR_SRP': _COGNITO_USER_ID,
                'SALT': 'a1b2c3d4',
                # Cognito's half of the SRP exchange: a 384-digit hexadecimal number, the size it sends.
                'SRP_B': 'ab' * 192,
                'SECRET_BLOCK': base64.b64encode(b'secret block').decode(),
            },
        },
        {'AuthFlow': 'USER_SRP_AUTH', 'ClientId': _APP_CLIENT_ID, 'AuthParameters': ANY},
    )
    stubber.add_response(
        'respond_to_auth_challenge',
        response,
        {
            'ClientId': _APP_CLIENT_ID,
            'ChallengeName': 'PASSWORD_VERIFIER',
            'ChallengeResponses': ANY,
        },
    )


def test_srp_sign_in_answers_the_authenticator_code_for_cognitos_own_user_id(
    stubbed_cognito_client,
):
    client, stubber = stubbed_cognito_client
    _expect_srp_password_check(
        stubber,
        {
            'ChallengeName': 'SOFTWARE_TOKEN_MFA',
            'Session': _CHALLENGE_SESSION,
            'ChallengeParameters': {'USER_ID_FOR_SRP': _COGNITO_USER_ID},
        },
    )
    _expect_authenticator_code(stubber, _COGNITO_USER_ID)

    assert sign_in(_build_settings_for_auth_flow('USER_SRP_AUTH'), client) == 'id-token'


def test_srp_sign_in_without_an_authenticator_returns_the_id_token(stubbed_cognito_client):
    client, stubber = stubbed_cognito_client
    _expect_srp_password_check(stubber, _SIGNED_IN_RESPONSE)

    assert sign_in(_build_settings_for_auth_flow('USER_SRP_AUTH'), client) == 'id-token'


def test_a_user_who_must_still_choose_a_password_is_told_to_set_up_in_the_web_application_first(
    stubbed_cognito_client,
):
    client, stubber = stubbed_cognito_client
    _expect_srp_password_check(
        stubber, {'ChallengeName': 'NEW_PASSWORD_REQUIRED', 'Session': _CHALLENGE_SESSION}
    )

    with pytest.raises(SignInError, match=f'^{re.escape(_SET_UP_IN_WEB_APP_MESSAGE)}$'):
        sign_in(_build_settings_for_auth_flow('USER_SRP_AUTH'), client)


def test_a_user_with_no_authenticator_app_is_told_to_set_up_in_the_web_application_first(
    stubbed_cognito_client,
):
    client, stubber = stubbed_cognito_client
    _expect_password_sign_in(stubber, {'ChallengeName': 'MFA_SETUP', 'Session': _CHALLENGE_SESSION})

    with pytest.raises(SignInError, match=f'^{re.escape(_SET_UP_IN_WEB_APP_MESSAGE)}$'):
        sign_in(_build_settings_for_auth_flow('USER_PASSWORD_AUTH'), client)


def test_a_challenge_the_tool_cannot_answer_raises_an_error_naming_it(stubbed_cognito_client):
    client, stubber = stubbed_cognito_client
    _expect_password_sign_in(stubber, {'ChallengeName': 'SMS_MFA', 'Session': _CHALLENGE_SESSION})

    with pytest.raises(
        SignInError, match=r'^Sign-in asked for SMS_MFA, which this tool cannot answer\.$'
    ):
        sign_in(_build_settings_for_auth_flow('USER_PASSWORD_AUTH'), client)


def test_a_sign_in_cognito_refuses_raises_an_error_giving_cognitos_reason(stubbed_cognito_client):
    client, stubber = stubbed_cognito_client
    stubber.add_client_error(
        'initiate_auth', 'NotAuthorizedException', 'Incorrect username or password.'
    )

    with pytest.raises(SignInError, match=r'^Sign-in failed: Incorrect username or password\.$'):
        sign_in(_build_settings_for_auth_flow('USER_PASSWORD_AUTH'), client)


def test_a_wrong_authenticator_code_raises_an_error_giving_cognitos_reason(stubbed_cognito_client):
    client, stubber = stubbed_cognito_client
    _expect_password_sign_in(
        stubber, {'ChallengeName': 'SOFTWARE_TOKEN_MFA', 'Session': _CHALLENGE_SESSION}
    )
    stubber.add_client_error(
        'respond_to_auth_challenge', 'CodeMismatchException', 'Invalid code received for user'
    )

    with pytest.raises(SignInError, match=r'^Sign-in failed: Invalid code received for user$'):
        sign_in(_build_settings_for_auth_flow('USER_PASSWORD_AUTH'), client)


def test_cognito_is_reached_at_the_endpoint_url_when_one_is_set():
    client = _create_cognito_client(Settings(cognito_endpoint_url='http://localhost:9229'))

    assert client.meta.endpoint_url == 'http://localhost:9229'


def test_cognito_is_reached_at_its_regional_address_when_no_endpoint_url_is_set():
    client = _create_cognito_client(Settings(cognito_endpoint_url='', cognito_region='us-west-2'))

    assert client.meta.endpoint_url == 'https://cognito-idp.us-west-2.amazonaws.com'
