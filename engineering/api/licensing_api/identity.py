"""Sign-in accounts in a Cognito user pool, for staff or for PAs: the Cognito mock locally, Cognito in AWS.

The Worker calls these when a staff member is created or anyone's authenticator is reset. The
API calls ``change_email`` itself when a PA confirms a new email, so that a refused address is
refused before anything is saved. ``boto3`` blocks, so each call runs in a thread.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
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
# A user who signed up and has not yet entered the code Cognito emailed to confirm their address.
_UNCONFIRMED_STATUS = 'UNCONFIRMED'


class EmailInUseError(Exception):
    """Cognito refused a new email because another account that confirmed it already has it."""


@dataclass(frozen=True)
class Account:
    """A user in the pool: the ID Cognito gave them (their ``sub``), and whether their email is confirmed.

    An account whose owner signed up and never entered the confirmation code has not shown that
    they can read mail sent to the address, so it does not keep anyone else from using it.
    """

    id: str
    email_confirmed: bool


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

    async def find_account(self, email: str) -> Account | None:
        """Return the user who has ``email``, or None when no user has it."""
        try:
            user = await self._call_cognito(
                'admin_get_user',
                lambda: self._client.admin_get_user(UserPoolId=self._user_pool_id, Username=email),
            )
        except ClientError as error:
            if _get_cognito_error_code(error) != 'UserNotFoundException':
                raise
            return None
        attributes = {
            attribute['Name']: attribute.get('Value', '')
            for attribute in user.get('UserAttributes', [])
        }
        return Account(
            id=attributes.get('sub', ''),
            email_confirmed=user.get('UserStatus') != _UNCONFIRMED_STATUS,
        )

    async def change_email(self, account_id: str, new_email: str) -> None:
        """Change the sign-in email of the user whose ID is ``account_id``, and mark it verified.

        The user is found by their ID, which never changes, rather than by their email. Safe to
        repeat: when that user already has ``new_email``, nothing more happens. An account that
        has ``new_email`` and never confirmed it is deleted first; the PA has confirmed the
        address with the code sent to it. Raises ``EmailInUseError`` when an account that
        confirmed ``new_email`` has it.
        """
        holder = await self.find_account(new_email)
        if holder is not None and holder.id == account_id:
            return
        if holder is not None and not holder.email_confirmed:
            await self._call_cognito(
                'admin_delete_user',
                lambda: self._client.admin_delete_user(
                    UserPoolId=self._user_pool_id, Username=new_email
                ),
            )
        try:
            await self._call_cognito(
                'admin_update_user_attributes',
                lambda: self._client.admin_update_user_attributes(
                    UserPoolId=self._user_pool_id,
                    Username=account_id,
                    UserAttributes=[
                        {'Name': 'email', 'Value': new_email},
                        {'Name': 'email_verified', 'Value': 'true'},
                    ],
                ),
            )
        except ClientError as error:
            if _get_cognito_error_code(error) == 'AliasExistsException':
                raise EmailInUseError from error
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
