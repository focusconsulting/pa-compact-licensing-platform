import ssl
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from urllib.parse import quote, urlencode

from pydantic_settings import BaseSettings


class UserPool(StrEnum):
    """The Cognito user pool an account is in. Staff accounts are created by an administrator; PAs create their own."""

    STAFF = 'staff'
    PA = 'pa'


@dataclass(frozen=True)
class CognitoPool:
    """A Cognito user pool the API accepts tokens from, and the web client people sign in to it with."""

    kind: UserPool
    pool_id: str
    client_id: str
    # The ``iss`` claim of the pool's tokens.
    issuer: str

    @property
    def jwks_url(self) -> str:
        """The URL of the pool's public signing keys, which Cognito serves under the pool's issuer."""
        return f'{self.issuer}/.well-known/jwks.json'


class Settings(BaseSettings):
    """API configuration, read from environment variables, with defaults for local development."""

    db_host: str = 'localhost'
    db_port: int = 5432
    db_name: str = 'licensing'
    db_user: str = 'licensing'
    db_password: str = 'invalid'
    # The CA bundle Postgres's certificate is verified against: the RDS bundle in AWS.
    # Empty locally, where Postgres has no TLS.
    db_ca_file: str = ''

    api_port: int = 8000
    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'] = 'INFO'
    environment: Literal['LOCAL_DEV', 'STAGING', 'PROD'] = 'LOCAL_DEV'
    # The deployed image's tag, which is its commit SHA; the task definition sets it.
    app_version: str = 'dev'
    otel_enabled: bool = False
    otel_collector_endpoint: str = 'http://localhost:4317'

    cognito_user_pool_id: str = 'invalid'
    cognito_region: str = 'us-east-1'
    cognito_client_id: str = 'invalid'
    cognito_pa_user_pool_id: str = 'invalid'
    cognito_pa_client_id: str = 'invalid'
    # The Cognito API base URL. Unset in AWS; the local stack points it at the local Cognito.
    cognito_endpoint_url: str | None = None
    # Whether an ID token must show a second factor (TOTP) in its `amr` claim. Turned off only by
    # the local `.env`: the local Cognito asks for a TOTP code but writes no `amr` into its tokens.
    cognito_require_amr_mfa: bool = True

    cors_origins: list[str] = ['http://localhost:3000']

    # Email over SMTP: maildev locally, SES's SMTP interface in AWS (STARTTLS on 587).
    smtp_host: str = 'localhost'
    smtp_port: int = 1025
    smtp_starttls: bool = False
    smtp_username: str = ''
    smtp_password: str = ''
    email_from_address: str = 'no-reply@licensing.localhost'
    # Where links in emails point: the client's origin.
    client_base_url: str = 'http://localhost:3000'
    # The Commission mailbox for operational notifications; empty sends none.
    commission_ops_email: str = ''

    # Documents over the S3 API (ADR-0017). The endpoint is unset in AWS; locally it is RustFS.
    # Credentials are boto3's own chain: the task role in AWS, AWS_* variables locally.
    s3_endpoint_url: str | None = None
    s3_region: str = 'us-east-1'
    s3_documents_bucket: str = 'documents'

    # FSMB's Physician Data Center (docs/fsmb.md): the mock locally, FSMB's demo server in
    # staging, production in prod. `me` is the roster the client credentials belong to.
    fsmb_api_url: str = 'http://localhost:8083'
    fsmb_client_id: str = ''
    fsmb_client_secret: str = ''
    fsmb_customer_key: str = 'me'

    # NCCPA's Board Certification Status API (docs/nccpa.md): the mock locally; NCCPA's sandbox and
    # production URLs once NCCPA issues them.
    nccpa_api_url: str = 'http://localhost:8082'
    nccpa_client_id: str = ''
    nccpa_client_secret: str = ''

    # Stripe, which takes card payments (docs/stripe.md): the mock locally, a Stripe sandbox in
    # staging. The webhook secret checks the signature on each event Stripe sends the API.
    stripe_api_url: str = 'http://localhost:8081'
    stripe_secret_key: str = ''
    stripe_webhook_secret: str = ''

    @property
    def db_url(self) -> str:
        """The asyncpg URL the app's database engine connects with."""
        return f'postgresql+asyncpg://{self._db_credentials}@{self.db_host}:{self.db_port}/{self.db_name}'

    @property
    def sync_db_url(self) -> str:
        """The plain ``postgresql://`` URL yoyo migrations connect with, verifying the server when ``db_ca_file`` is set."""
        url = f'postgresql://{self._db_credentials}@{self.db_host}:{self.db_port}/{self.db_name}'
        if not self.db_ca_file:
            return url
        return f'{url}?{urlencode({"sslmode": "verify-full", "sslrootcert": self.db_ca_file})}'

    @property
    def db_connect_args(self) -> dict[str, ssl.SSLContext]:
        """What the asyncpg engine connects with beyond its URL: a context that verifies the server when ``db_ca_file`` is set."""
        if not self.db_ca_file:
            return {}
        return {'ssl': ssl.create_default_context(cafile=self.db_ca_file)}

    @property
    def _db_credentials(self) -> str:
        """``user:password`` percent-encoded: generated passwords contain ``#``, ``?``, ``:`` and other URL delimiters."""
        return f'{quote(self.db_user, safe="")}:{quote(self.db_password, safe="")}'

    @property
    def cognito_pools(self) -> tuple[CognitoPool, ...]:
        """The staff pool and the PA pool, each with its issuer under ``cognito_endpoint_url`` when it is set (the local Cognito)."""
        endpoint = (
            self.cognito_endpoint_url or f'https://cognito-idp.{self.cognito_region}.amazonaws.com'
        ).rstrip('/')
        return (
            CognitoPool(
                UserPool.STAFF,
                self.cognito_user_pool_id,
                self.cognito_client_id,
                f'{endpoint}/{self.cognito_user_pool_id}',
            ),
            CognitoPool(
                UserPool.PA,
                self.cognito_pa_user_pool_id,
                self.cognito_pa_client_id,
                f'{endpoint}/{self.cognito_pa_user_pool_id}',
            ),
        )

    def get_cognito_pool(self, kind: UserPool) -> CognitoPool:
        """Return the staff pool or the PA pool, whichever ``kind`` names."""
        return next(pool for pool in self.cognito_pools if pool.kind is kind)


settings = Settings()


def get_settings() -> Settings:
    """Return the process's ``Settings``. A FastAPI dependency, so tests can override it."""
    return settings
