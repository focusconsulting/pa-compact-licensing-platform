import ssl
from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url
from yoyo.connections import parse_uri

from licensing_api.config import CognitoPool, Settings, UserPool, get_settings, settings
from licensing_api.serve import write_self_signed_certificate


def test_each_pools_issuer_is_the_regional_cognito_url_when_no_endpoint_is_set():
    settings = Settings(
        cognito_endpoint_url=None,
        cognito_region='us-west-2',
        cognito_user_pool_id='us-west-2_staff',
        cognito_client_id='staff-client',
        cognito_pa_user_pool_id='us-west-2_pa',
        cognito_pa_client_id='pa-client',
    )

    assert settings.cognito_pools == (
        CognitoPool(
            UserPool.STAFF,
            'us-west-2_staff',
            'staff-client',
            'https://cognito-idp.us-west-2.amazonaws.com/us-west-2_staff',
        ),
        CognitoPool(
            UserPool.PA,
            'us-west-2_pa',
            'pa-client',
            'https://cognito-idp.us-west-2.amazonaws.com/us-west-2_pa',
        ),
    )


def test_each_pools_issuer_is_under_the_configured_endpoint():
    settings = Settings(
        cognito_endpoint_url='http://localhost:9229/',
        cognito_user_pool_id='local_licensing',
        cognito_pa_user_pool_id='local_pa',
    )

    assert [pool.issuer for pool in settings.cognito_pools] == [
        'http://localhost:9229/local_licensing',
        'http://localhost:9229/local_pa',
    ]


def test_a_pools_jwks_url_is_under_its_issuer():
    settings = Settings(cognito_endpoint_url=None, cognito_pa_user_pool_id='us-east-1_pa')

    assert settings.get_cognito_pool(UserPool.PA).jwks_url == (
        'https://cognito-idp.us-east-1.amazonaws.com/us-east-1_pa/.well-known/jwks.json'
    )


def test_requiring_a_second_factor_at_sign_in_is_on_unless_configured_off():
    """``cognito_require_amr_mfa`` makes the API refuse a token whose ``amr`` claim, the list of how the user signed in, has no ``mfa``.

    Were the default to change, a deployment that does not set it would accept sign-ins made
    with a password alone.
    """
    assert Settings.model_fields['cognito_require_amr_mfa'].default is True


@pytest.mark.parametrize('name', ['LOCAL_DEV', 'STAGING', 'PROD'])
def test_environment_accepts_each_deployed_environment_name(
    name: Literal['LOCAL_DEV', 'STAGING', 'PROD'],
):
    assert Settings(environment=name).environment == name


def test_environment_rejects_an_unknown_name():
    with pytest.raises(ValidationError):
        Settings(environment='DEV')  # pyright: ignore[reportArgumentType] -- the rejection under test


# Every character with a meaning in a URL that the generated database password may contain
# (random_password in the infrastructure's secrets.tf).
PASSWORD_WITH_URL_SPECIAL_CHARACTERS = 'a#b?c:d[e]{f}%g<h>i!j^k&l*m(n)o=p+q'


def test_db_urls_keep_a_password_with_url_special_characters_intact():
    settings = Settings(
        db_user='licensing',
        db_password=PASSWORD_WITH_URL_SPECIAL_CHARACTERS,
        db_host='db',
        db_port=5432,
    )

    async_url = make_url(settings.db_url)
    sync_url = parse_uri(settings.sync_db_url)

    assert (async_url.password, async_url.host, async_url.port) == (
        PASSWORD_WITH_URL_SPECIAL_CHARACTERS,
        'db',
        5432,
    )
    assert (sync_url.password, sync_url.hostname, sync_url.port) == (
        PASSWORD_WITH_URL_SPECIAL_CHARACTERS,
        'db',
        5432,
    )


def test_get_settings_returns_the_process_settings():
    assert get_settings() is settings


def test_db_connections_are_unverified_without_a_ca_file():
    settings = Settings(db_ca_file='')

    assert settings.db_connect_args == {}
    assert parse_uri(settings.sync_db_url).args == {}


def test_db_connections_verify_the_server_against_the_ca_file(tmp_path: Path):
    ca_file, _ = write_self_signed_certificate(tmp_path / 'ca dir')
    settings = Settings(db_ca_file=str(ca_file), db_password=PASSWORD_WITH_URL_SPECIAL_CHARACTERS)

    context = settings.db_connect_args['ssl']
    sync_url = parse_uri(settings.sync_db_url)

    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname
    assert len(context.get_ca_certs()) == 1
    assert sync_url.args == {'sslmode': 'verify-full', 'sslrootcert': str(ca_file)}
    assert sync_url.password == PASSWORD_WITH_URL_SPECIAL_CHARACTERS


def test_the_rds_certificate_bundle_in_certs_loads_as_a_trust_store():
    """Reads the bundle that AWS database connections are verified against, so that a damaged file fails here and not at the first connection in AWS."""
    bundle = Path(__file__).parent.parent / 'certs' / 'rds-global-bundle.pem'

    assert Settings(db_ca_file=str(bundle)).db_connect_args['ssl'].get_ca_certs()
