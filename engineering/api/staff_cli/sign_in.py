"""Signs the person running the tool in to Cognito with their password and authenticator code, for an ID token.

Deployed environments accept only Secure Remote Password (SRP) sign-in, which proves the
password without sending it. boto3 cannot do the calculation it needs, so pycognito does. This
module only returns the token; ``session.py`` saves it for the commands that follow.
"""

from __future__ import annotations

from collections.abc import Mapping
from getpass import getpass
from typing import TYPE_CHECKING, Any

import boto3
from botocore.exceptions import ClientError
from pycognito.aws_srp import AWSSRP
from pycognito.exceptions import ForceChangePasswordException, SoftwareTokenMFAChallengeException

from staff_cli.settings import Settings

if TYPE_CHECKING:
    from mypy_boto3_cognito_idp import CognitoIdentityProviderClient

# Cognito asks a user who has never signed in to choose a password, and a user without an
# authenticator app (new, or after a reset) to set one up. Only the web application does both.
_CHALLENGES_ONLY_THE_WEB_APP_ANSWERS = {'NEW_PASSWORD_REQUIRED', 'MFA_SETUP'}
_SET_UP_IN_WEB_APP_MESSAGE = (
    'Sign in to the web application first to set your password and authenticator app.'
)


class SignInError(Exception):
    """Sign-in did not end with a token. The message is for the person signing in."""


def sign_in(settings: Settings, cognito: CognitoIdentityProviderClient | None = None) -> str:
    """Ask the person signing in for their email, password, and authenticator code, and return their ID token.

    ``cognito`` replaces the Cognito client, so tests can answer for Cognito. With None, a
    client for the pool in ``settings`` is created. Raises ``SignInError`` when Cognito refuses
    the sign-in or asks for something this tool cannot answer.
    """
    cognito = cognito or _create_cognito_client(settings)
    email = input('Email: ').strip().lower()
    # getpass's own prompt asks for the password without showing what is typed.
    entered_password = getpass()
    try:
        response = _begin_cognito_sign_in(settings, cognito, email, entered_password)
        if response.get('ChallengeName') == 'SOFTWARE_TOKEN_MFA':
            response = _answer_authenticator_code(settings, cognito, email, response)
    except ClientError as error:
        # Cognito's message, such as "Incorrect username or password.", is meant for the user.
        raise SignInError(f'Sign-in failed: {error.response.get("Error", {}).get("Message")}')
    if 'AuthenticationResult' in response:
        return response['AuthenticationResult']['IdToken']
    challenge = response.get('ChallengeName')
    if challenge in _CHALLENGES_ONLY_THE_WEB_APP_ANSWERS:
        raise SignInError(_SET_UP_IN_WEB_APP_MESSAGE)
    raise SignInError(f'Sign-in asked for {challenge}, which this tool cannot answer.')


def _begin_cognito_sign_in(
    settings: Settings,
    cognito: CognitoIdentityProviderClient,
    email: str,
    entered_password: str,
) -> Mapping[str, Any]:
    """Start signing in to Cognito as ``email`` with ``entered_password``, in the sign-in flow
    that ``settings`` names.

    Returns Cognito's tokens, or the challenge it sets next, such as an authenticator code.
    """
    if settings.cognito_auth_flow == 'USER_PASSWORD_AUTH':
        return cognito.initiate_auth(
            AuthFlow='USER_PASSWORD_AUTH',
            ClientId=settings.cognito_client_id,
            AuthParameters={'USERNAME': email, 'PASSWORD': entered_password},
        )
    return _begin_srp_sign_in(settings, cognito, email, entered_password)


def _begin_srp_sign_in(
    settings: Settings,
    cognito: CognitoIdentityProviderClient,
    email: str,
    entered_password: str,
) -> Mapping[str, Any]:
    """Start a Secure Remote Password sign-in, and return Cognito's tokens or the challenge it sets next."""
    srp = AWSSRP(
        email,
        entered_password,
        pool_id=settings.cognito_user_pool_id,
        client_id=settings.cognito_client_id,
        client=cognito,
    )
    # pycognito raises its own exceptions for two challenges. These turn them back into the
    # challenge names the password flow returns, so both flows end the same way.
    try:
        return srp.authenticate_user()
    except ForceChangePasswordException:
        return {'ChallengeName': 'NEW_PASSWORD_REQUIRED'}
    except SoftwareTokenMFAChallengeException as challenge:
        return challenge.get_tokens()


def _answer_authenticator_code(
    settings: Settings,
    cognito: CognitoIdentityProviderClient,
    email: str,
    challenge: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Ask the person signing in for their authenticator code, send it in answer to ``challenge``, and return Cognito's reply."""
    code = input('Authenticator code: ').strip()
    # After an SRP sign-in, Cognito names the user by its own ID rather than the email they typed.
    username = challenge.get('ChallengeParameters', {}).get('USER_ID_FOR_SRP', email)
    return cognito.respond_to_auth_challenge(
        ClientId=settings.cognito_client_id,
        ChallengeName='SOFTWARE_TOKEN_MFA',
        Session=challenge['Session'],
        ChallengeResponses={'USERNAME': username, 'SOFTWARE_TOKEN_MFA_CODE': code},
    )


def _create_cognito_client(settings: Settings) -> CognitoIdentityProviderClient:
    """Create the boto3 client for Cognito in the region, and at the endpoint, ``settings`` name."""
    # Signing in needs no AWS credentials, only the app client's ID.
    return boto3.client(
        'cognito-idp',
        endpoint_url=settings.cognito_endpoint_url,
        region_name=settings.cognito_region,
    )
