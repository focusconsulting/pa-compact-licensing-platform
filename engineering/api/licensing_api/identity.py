"""Staff sign-in accounts in the Cognito user pool: the Cognito mock locally, Cognito in AWS.

The Worker calls these when a staff member is created or their authenticator is reset; a request
never does. ``boto3`` blocks, so each call runs in a thread.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from licensing_api.config import Settings

if TYPE_CHECKING:
    from mypy_boto3_cognito_idp import CognitoIdentityProviderClient

logger = logging.getLogger(__name__)

# A user who has never signed in still has the temporary password Cognito emailed them.
_NOT_YET_SIGNED_IN = 'FORCE_CHANGE_PASSWORD'


class IdentityProvider:
    """One user pool. Users are named by email, which the pool uses as the username."""

    def __init__(self, client: CognitoIdentityProviderClient, user_pool_id: str) -> None:
        self._client = client
        self._user_pool_id = user_pool_id

    async def invite(self, email: str) -> None:
        """Create the user, and Cognito emails them a temporary password.

        Safe to repeat: if the user exists and has not yet signed in, the invitation is sent
        again with a new temporary password; if they have signed in, nothing happens.
        """
        try:
            await self._call('admin_create_user', lambda: self._create(email))
        except ClientError as error:
            if _code(error) != 'UsernameExistsException':
                raise
            existing = await self._call(
                'admin_get_user',
                lambda: self._client.admin_get_user(UserPoolId=self._user_pool_id, Username=email),
            )
            if existing.get('UserStatus') == _NOT_YET_SIGNED_IN:
                await self._call('admin_create_user', lambda: self._create(email, resend=True))

    async def remove_authenticator(self, email: str) -> None:
        """Remove the user's authenticator app, so their next sign-in asks them to add one.

        A user with no authenticator is already in that state.
        """
        try:
            await self._call(
                'admin_delete_software_token',
                lambda: self._client.admin_delete_software_token(
                    UserPoolId=self._user_pool_id, Username=email
                ),
            )
        except ClientError as error:
            if _code(error) != 'ResourceNotFoundException':
                raise

    def _create(self, email: str, *, resend: bool = False) -> object:
        if resend:
            return self._client.admin_create_user(
                UserPoolId=self._user_pool_id,
                Username=email,
                MessageAction='RESEND',
                DesiredDeliveryMediums=['EMAIL'],
            )
        return self._client.admin_create_user(
            UserPoolId=self._user_pool_id,
            Username=email,
            UserAttributes=[
                {'Name': 'email', 'Value': email},
                {'Name': 'email_verified', 'Value': 'true'},
            ],
            DesiredDeliveryMediums=['EMAIL'],
        )

    async def _call[T](self, operation: str, call: Callable[[], T]) -> T:
        started = time.monotonic()
        try:
            result = await asyncio.to_thread(call)
        except ClientError as error:
            logger.info(
                'Cognito call',
                extra={
                    'operation': operation,
                    'duration_ms': _since(started),
                    'outcome': 'error',
                    'error_code': _code(error),
                },
            )
            raise
        logger.info(
            'Cognito call',
            extra={'operation': operation, 'duration_ms': _since(started), 'outcome': 'ok'},
        )
        return result


def _code(error: ClientError) -> str:
    return error.response.get('Error', {}).get('Code', '')


def _since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def create_identity_provider(settings: Settings) -> IdentityProvider:
    """The user pool for these settings.

    Credentials come from boto3's own chain, never from settings: the task role in AWS, the
    standard ``AWS_*`` variables locally, which the Cognito mock accepts whatever their value.
    """
    client = boto3.client(
        'cognito-idp',
        endpoint_url=settings.cognito_endpoint_url,
        region_name=settings.cognito_region,
        config=Config(connect_timeout=5, read_timeout=10, retries={'mode': 'standard'}),
    )
    return IdentityProvider(client, settings.cognito_user_pool_id)
