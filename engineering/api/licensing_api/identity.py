"""Sign-in accounts in a Cognito user pool, for staff or for PAs: the Cognito mock locally, Cognito in AWS.

The Worker calls these when a staff member is created or anyone's authenticator is reset; a
request never does. ``boto3`` blocks, so each call runs in a thread.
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

from licensing_api.config import Settings, UserPool

if TYPE_CHECKING:
    from mypy_boto3_cognito_idp import CognitoIdentityProviderClient

logger = logging.getLogger(__name__)

# A user who has never signed in still has the temporary password Cognito emailed them.
_NEVER_SIGNED_IN_STATUS = 'FORCE_CHANGE_PASSWORD'


class IdentityProvider:
    """Creates and updates users in one Cognito user pool. A user's email is their username in the pool."""

    def __init__(self, client: CognitoIdentityProviderClient, user_pool_id: str) -> None:
        self._client = client
        self._user_pool_id = user_pool_id

    async def invite_user(self, email: str) -> None:
        """Create the user, and Cognito emails them a temporary password.

        Safe to repeat: if the user exists and has not yet signed in, the invitation is sent
        again with a new temporary password; if they have signed in, nothing happens.
        """
        try:
            await self._call_cognito('admin_create_user', lambda: self._create_user(email))
        except ClientError as error:
            if _get_cognito_error_code(error) != 'UsernameExistsException':
                raise
            existing = await self._call_cognito(
                'admin_get_user',
                lambda: self._client.admin_get_user(UserPoolId=self._user_pool_id, Username=email),
            )
            if existing.get('UserStatus') == _NEVER_SIGNED_IN_STATUS:
                await self._call_cognito(
                    'admin_create_user', lambda: self._resend_invitation(email)
                )

    async def remove_authenticator(self, email: str) -> None:
        """Remove the user's authenticator app, so their next sign-in asks them to add one.

        A user with no authenticator is already in that state.
        """
        try:
            await self._call_cognito(
                'admin_delete_software_token',
                lambda: self._client.admin_delete_software_token(
                    UserPoolId=self._user_pool_id, Username=email
                ),
            )
        except ClientError as error:
            if _get_cognito_error_code(error) != 'ResourceNotFoundException':
                raise

    def _resend_invitation(self, email: str) -> None:
        """Have Cognito email the existing user with ``email`` a new temporary password."""
        # Cognito sends an invitation again through the call that creates a user, with this action.
        self._client.admin_create_user(
            UserPoolId=self._user_pool_id,
            Username=email,
            MessageAction='RESEND',
            DesiredDeliveryMediums=['EMAIL'],
        )

    def _create_user(self, email: str) -> None:
        """Create the user with ``email`` in Cognito, which emails them a temporary password."""
        self._client.admin_create_user(
            UserPoolId=self._user_pool_id,
            Username=email,
            UserAttributes=[
                {'Name': 'email', 'Value': email},
                {'Name': 'email_verified', 'Value': 'true'},
            ],
            DesiredDeliveryMediums=['EMAIL'],
        )

    async def _call_cognito[T](self, operation: str, call: Callable[[], T]) -> T:
        """Run ``call``, a blocking boto3 call, in a thread, log how long it took, and return its result.

        ``operation`` is the name of the Cognito operation, for the log. A ``ClientError`` is
        logged with its error code and raised again.
        """
        started = time.monotonic()
        try:
            result = await asyncio.to_thread(call)
        except ClientError as error:
            logger.info(
                'Cognito call',
                extra={
                    'operation': operation,
                    'duration_ms': _get_milliseconds_since(started),
                    'outcome': 'error',
                    'error_code': _get_cognito_error_code(error),
                },
            )
            raise
        logger.info(
            'Cognito call',
            extra={
                'operation': operation,
                'duration_ms': _get_milliseconds_since(started),
                'outcome': 'ok',
            },
        )
        return result


def _get_cognito_error_code(error: ClientError) -> str:
    """Return the code Cognito gave for ``error``, such as ``UserNotFoundException``, or '' when it gave none."""
    return error.response.get('Error', {}).get('Code', '')


def _get_milliseconds_since(started: float) -> int:
    """Return the whole milliseconds from ``started``, a ``time.monotonic()`` reading, to now."""
    return round((time.monotonic() - started) * 1000)


def create_identity_provider(settings: Settings, pool: UserPool) -> IdentityProvider:
    """Build the ``IdentityProvider`` for the staff or PA user pool these settings name.

    Credentials come from boto3's own chain, never from settings: the task role in AWS, the
    standard ``AWS_*`` variables locally, which the Cognito mock accepts whatever their value.
    """
    client = boto3.client(
        'cognito-idp',
        endpoint_url=settings.cognito_endpoint_url,
        region_name=settings.cognito_region,
        config=Config(connect_timeout=5, read_timeout=10, retries={'mode': 'standard'}),
    )
    return IdentityProvider(client, settings.get_cognito_pool(pool).pool_id)
