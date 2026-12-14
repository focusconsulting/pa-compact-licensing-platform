#!/usr/bin/env python3
"""Create the local user pool, app client, and users in Floci, set up as cognito.tf sets up Cognito.

Floci runs this once it is ready to answer requests. Every user in users.json is created; each
one not marked `invited` is given the shared password and enrolled in an authenticator, with the
same calls the browser makes when a user scans the QR code. An invited user keeps a temporary
password and has no authenticator, as a staff member has after an administrator invites them.

The secret keys are saved last, so the container reports healthy only once every user is enrolled.
When the data volume already holds the pool, from an earlier start, this does nothing.
"""

import json
import os
import sys
from pathlib import Path

import boto3
from totp import AUTHENTICATOR_KEYS_FILE, authenticator_code_for_key

POOL_ID = 'local_licensing'
# Also the client's ID: the pool's tags tell Floci to use a client's name as its ID.
APP_CLIENT_NAME = 'licensing-local-client'

# Local-only values, shown in this mock's README. No deployed pool has these users.
LOCAL_USER_PASSWORD = 'Local-Passw0rd!'
TEMPORARY_PASSWORD = 'Temp-Passw0rd!'

USERS_FILE = Path('/opt/local-cognito/users.json')

cognito = boto3.client('cognito-idp')


def _local_pool_exists() -> bool:
    try:
        cognito.describe_user_pool(UserPoolId=POOL_ID)
    except cognito.exceptions.ResourceNotFoundException:
        return False
    return True


def _create_pool() -> None:
    cognito.create_user_pool(
        PoolName=POOL_ID,
        UsernameAttributes=['email'],
        AutoVerifiedAttributes=['email'],
        AdminCreateUserConfig={'AllowAdminCreateUserOnly': True},
        Policies={
            'PasswordPolicy': {
                'MinimumLength': 12,
                'RequireLowercase': True,
                'RequireUppercase': True,
                'RequireNumbers': True,
                'RequireSymbols': False,
                'TemporaryPasswordValidityDays': 7,
            }
        },
        # Floci reads these tags to give the pool, and the client created in it, fixed IDs, so the
        # API's and the client's .env.example files can name them.
        UserPoolTags={'floci:override-id': POOL_ID, 'floci:override-cognito-client-id': 'use-name'},
    )
    cognito.set_user_pool_mfa_config(
        UserPoolId=POOL_ID,
        MfaConfiguration='ON',
        SoftwareTokenMfaConfiguration={'Enabled': True},
    )


def _create_app_client() -> None:
    cognito.create_user_pool_client(
        UserPoolId=POOL_ID,
        ClientName=APP_CLIENT_NAME,
        GenerateSecret=False,
        AuthSessionValidity=15,
        # The browser signs in with SRP, as deployed. Password sign-in is also allowed, unlike in
        # cognito.tf, for the staff command-line tool: its SRP library does not send the sign-in
        # session with its password proof, which Floci requires. The browser has no setting that
        # picks password sign-in.
        ExplicitAuthFlows=[
            'ALLOW_USER_SRP_AUTH',
            'ALLOW_USER_PASSWORD_AUTH',
            'ALLOW_REFRESH_TOKEN_AUTH',
        ],
    )


def _create_user(email: str) -> None:
    cognito.admin_create_user(
        UserPoolId=POOL_ID,
        Username=email,
        TemporaryPassword=TEMPORARY_PASSWORD,
        MessageAction='SUPPRESS',
        UserAttributes=[
            {'Name': 'email', 'Value': email},
            {'Name': 'email_verified', 'Value': 'true'},
        ],
    )


def _start_authenticator_setup(email: str) -> str:
    """Sign in with the shared password, and return the session in which Floci asks for an authenticator."""
    sign_in = cognito.initiate_auth(
        ClientId=APP_CLIENT_NAME,
        AuthFlow='USER_PASSWORD_AUTH',
        AuthParameters={'USERNAME': email, 'PASSWORD': LOCAL_USER_PASSWORD},
    )
    if sign_in.get('ChallengeName') != 'MFA_SETUP':
        raise RuntimeError(
            f'{email}: expected to be asked to set up an authenticator, got {sign_in}'
        )
    return sign_in['Session']


def _set_password_and_enrol_authenticator(email: str) -> str:
    """Give the user the shared password, enrol an authenticator, and return its secret key."""
    cognito.admin_set_user_password(
        UserPoolId=POOL_ID, Username=email, Password=LOCAL_USER_PASSWORD, Permanent=True
    )
    association = cognito.associate_software_token(Session=_start_authenticator_setup(email))
    secret_key = association['SecretCode']
    verification = cognito.verify_software_token(
        Session=association['Session'], UserCode=authenticator_code_for_key(secret_key)
    )
    if verification['Status'] != 'SUCCESS':
        raise RuntimeError(f'{email}: the authenticator code was not accepted')
    cognito.respond_to_auth_challenge(
        ClientId=APP_CLIENT_NAME,
        ChallengeName='MFA_SETUP',
        Session=verification['Session'],
        ChallengeResponses={'USERNAME': email},
    )
    return secret_key


def _save_authenticator_keys(secret_keys_by_email: dict[str, str]) -> None:
    """Write the keys through a temporary file, so the health check never reads half a file."""
    AUTHENTICATOR_KEYS_FILE.parent.mkdir(parents=True, exist_ok=True)
    partial_file = AUTHENTICATOR_KEYS_FILE.with_suffix('.partial')
    partial_file.write_text(json.dumps(secret_keys_by_email, indent=2))
    os.replace(partial_file, AUTHENTICATOR_KEYS_FILE)


def main() -> int:
    """Create the pool, client, and users, unless an earlier start already did."""
    if _local_pool_exists():
        print(f'Pool {POOL_ID} already exists; keeping its users.')
        return 0
    _create_pool()
    _create_app_client()
    secret_keys_by_email = {}
    for user in json.loads(USERS_FILE.read_text()):
        _create_user(user['email'])
        if not user.get('invited'):
            secret_keys_by_email[user['email']] = _set_password_and_enrol_authenticator(
                user['email']
            )
    _save_authenticator_keys(secret_keys_by_email)
    print(f'Created pool {POOL_ID} with {len(secret_keys_by_email)} enrolled users.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
