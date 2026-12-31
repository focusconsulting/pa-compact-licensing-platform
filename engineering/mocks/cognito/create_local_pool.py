#!/usr/bin/env python3
"""Create the local user pools, app clients, and users in the Cognito mock.

The Cognito mock is Floci, an emulator of AWS services, standing in for Cognito locally. Floci
runs this script once it is ready to answer requests. The pools' settings are copied by hand from
engineering/infrastructure/iac/components/app/opentofu/cognito.tf, so a change to a setting there
is made here too. There are two pools, as deployed: one for staff, which only an administrator
can add to, and one for PAs, who create their own accounts.
Every user in users.json is created, in the PA pool when marked `"pool": "pa"` and in the staff
pool otherwise. Each one not marked `invited` is given the shared password and enrolled in an
authenticator, with the same calls the browser makes when a user scans the QR code. An invited
user keeps a temporary password and has no authenticator, as a staff member has after an
administrator invites them.

The authenticators' secret keys are saved last, in the file the container's health check waits
for, so the container reports healthy only once every user is enrolled. When the data volume
already holds both pools, from an earlier start, this script does nothing. When the volume holds
only one of the two pools, both are created again.
"""

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import boto3
from totp import AUTHENTICATOR_KEYS_FILE, get_authenticator_code_for_key


@dataclass(frozen=True)
class LocalPool:
    """One local user pool and its app client.

    A tag on the pool tells Floci to use the app client's name as the client's ID, so the ID is
    the same on every machine.
    """

    pool_id: str
    app_client_name: str
    self_signup: bool
    usernames_case_sensitive: bool


STAFF_POOL = LocalPool(
    pool_id='local_licensing',
    app_client_name='licensing-local-client',
    self_signup=False,
    usernames_case_sensitive=True,
)
# The pool ID has exactly one underscore, like a real Cognito pool ID (`us-east-1_AbC123`). The
# browser's sign-in library uses only the part after the first underscore, up to any second one,
# so a sign-in to a pool named `local_pa_pool` would fail.
PA_POOL = LocalPool(
    pool_id='local_pa',
    app_client_name='licensing-local-pa-client',
    self_signup=True,
    usernames_case_sensitive=False,
)
POOLS = (STAFF_POOL, PA_POOL)

# Local-only values, shown in this mock's README. No deployed pool has these users.
LOCAL_USER_PASSWORD = 'Local-Passw0rd!'
TEMPORARY_PASSWORD = 'Temp-Passw0rd!'

USERS_FILE = Path('/opt/local-cognito/users.json')

cognito = boto3.client('cognito-idp')


def _pool_exists(pool: LocalPool) -> bool:
    try:
        cognito.describe_user_pool(UserPoolId=pool.pool_id)
    except cognito.exceptions.ResourceNotFoundException:
        return False
    return True


def _create_pool(pool: LocalPool) -> None:
    # A PA confirms their email with a code before they can sign in. The email's wording is
    # copied from cognito.tf.
    signup_settings = (
        {
            'VerificationMessageTemplate': {
                'DefaultEmailOption': 'CONFIRM_WITH_CODE',
                'EmailSubject': 'Your PA Compact confirmation code',
                'EmailMessage': (
                    'Your PA Compact confirmation code is {####}. It works for 24 hours.'
                ),
            },
            'AccountRecoverySetting': {
                'RecoveryMechanisms': [{'Name': 'verified_email', 'Priority': 1}]
            },
        }
        if pool.self_signup
        else {}
    )
    cognito.create_user_pool(
        PoolName=pool.pool_id,
        UsernameAttributes=['email'],
        UsernameConfiguration={'CaseSensitive': pool.usernames_case_sensitive},
        AutoVerifiedAttributes=['email'],
        AdminCreateUserConfig={'AllowAdminCreateUserOnly': not pool.self_signup},
        # Copied from cognito_password_policy in cognito.tf.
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
        # Floci reads these tags and gives the pool, and the app client created in it, fixed IDs,
        # so the .env.example files of the API and of the web client can name them.
        UserPoolTags={
            'floci:override-id': pool.pool_id,
            'floci:override-cognito-client-id': 'use-name',
        },
        **signup_settings,
    )
    cognito.set_user_pool_mfa_config(
        UserPoolId=pool.pool_id,
        MfaConfiguration='ON',
        SoftwareTokenMfaConfiguration={'Enabled': True},
    )


def _create_app_client(pool: LocalPool) -> None:
    cognito.create_user_pool_client(
        UserPoolId=pool.pool_id,
        ClientName=pool.app_client_name,
        GenerateSecret=False,
        # The minutes a sign-in may take, and the token lifetimes below, are copied from the app
        # clients in cognito.tf.
        AuthSessionValidity=15,
        # The browser proves it knows the password without sending it, the only sign-in a
        # deployed environment allows. Sending the password is also allowed here, for this script
        # and for `just staff`, whose sign-in library Floci does not accept.
        ExplicitAuthFlows=[
            'ALLOW_USER_SRP_AUTH',
            'ALLOW_USER_PASSWORD_AUTH',
            'ALLOW_REFRESH_TOKEN_AUTH',
        ],
        PreventUserExistenceErrors='ENABLED',
        EnableTokenRevocation=True,
        IdTokenValidity=10,
        AccessTokenValidity=10,
        RefreshTokenValidity=12,
        TokenValidityUnits={
            'IdToken': 'minutes',
            'AccessToken': 'minutes',
            'RefreshToken': 'hours',
        },
    )


def _create_user(pool: LocalPool, email: str) -> None:
    cognito.admin_create_user(
        UserPoolId=pool.pool_id,
        Username=email,
        TemporaryPassword=TEMPORARY_PASSWORD,
        MessageAction='SUPPRESS',
        UserAttributes=[
            {'Name': 'email', 'Value': email},
            {'Name': 'email_verified', 'Value': 'true'},
        ],
    )


def _start_authenticator_setup(pool: LocalPool, email: str) -> str:
    """Sign in with the shared password, and return the session in which Floci asks for an authenticator."""
    sign_in = cognito.initiate_auth(
        ClientId=pool.app_client_name,
        AuthFlow='USER_PASSWORD_AUTH',
        AuthParameters={'USERNAME': email, 'PASSWORD': LOCAL_USER_PASSWORD},
    )
    if sign_in.get('ChallengeName') != 'MFA_SETUP':
        raise RuntimeError(
            f'{email}: expected to be asked to set up an authenticator, got {sign_in}'
        )
    return sign_in['Session']


def _set_password_and_enrol_authenticator(pool: LocalPool, email: str) -> str:
    """Give the user the shared password, enrol an authenticator, and return its secret key."""
    cognito.admin_set_user_password(
        UserPoolId=pool.pool_id, Username=email, Password=LOCAL_USER_PASSWORD, Permanent=True
    )
    association = cognito.associate_software_token(Session=_start_authenticator_setup(pool, email))
    secret_key = association['SecretCode']
    verification = cognito.verify_software_token(
        Session=association['Session'], UserCode=get_authenticator_code_for_key(secret_key)
    )
    if verification['Status'] != 'SUCCESS':
        raise RuntimeError(f'{email}: the authenticator code was not accepted')
    cognito.respond_to_auth_challenge(
        ClientId=pool.app_client_name,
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
    """Create the pools, clients, and users, unless an earlier start already did."""
    existing_pools = [pool for pool in POOLS if _pool_exists(pool)]
    if len(existing_pools) == len(POOLS):
        print('The local pools already exist; keeping their users.')
        return 0
    AUTHENTICATOR_KEYS_FILE.unlink(missing_ok=True)
    for pool in existing_pools:
        cognito.delete_user_pool(UserPoolId=pool.pool_id)
    for pool in POOLS:
        _create_pool(pool)
        _create_app_client(pool)
    secret_keys_by_email = {}
    for user in json.loads(USERS_FILE.read_text()):
        pool = PA_POOL if user.get('pool') == 'pa' else STAFF_POOL
        _create_user(pool, user['email'])
        if not user.get('invited'):
            secret_keys_by_email[user['email']] = _set_password_and_enrol_authenticator(
                pool, user['email']
            )
    _save_authenticator_keys(secret_keys_by_email)
    print(f'Created the local pools with {len(secret_keys_by_email)} enrolled users.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
