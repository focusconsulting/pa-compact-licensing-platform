"""The staff tool's settings: the local `.env`, or exports from `just cognito-env <env>`."""

from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Where the tool signs in and which API it calls, read from environment variables."""

    api_base_url: str = 'http://localhost:8000'
    cognito_region: str = 'us-east-1'
    cognito_user_pool_id: str = 'invalid'
    cognito_client_id: str = 'invalid'
    # The Cognito API base URL. Unset or empty in AWS; the local stack points it at the local Cognito.
    cognito_endpoint_url: str | None = None
    # USER_SRP_AUTH proves the password without sending it, the only sign-in deployed environments
    # accept. The local `.env` sends the password instead; engineering/mocks/cognito/README.md says why.
    cognito_auth_flow: Literal['USER_SRP_AUTH', 'USER_PASSWORD_AUTH'] = 'USER_SRP_AUTH'
    # The password a deployed environment can ask for before serving anything, API calls included.
    # Unset locally and where the environment has none.
    site_username: str | None = None
    site_password: str | None = None

    @field_validator('cognito_endpoint_url')
    @classmethod
    def _treat_empty_as_unset(cls, value: str | None) -> str | None:
        """Return None for an empty ``COGNITO_ENDPOINT_URL``, which means the same as leaving it unset."""
        return value or None
