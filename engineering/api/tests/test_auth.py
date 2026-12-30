import base64
import hashlib
import hmac
import json
import uuid
from unittest.mock import MagicMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from licensing_api.auth import AuthClaims, _get_jwks, _verify_token
from licensing_api.config import Settings, UserPool
from licensing_api.errors import AppError, ErrorCode
from tests.conftest import TEST_SETTINGS, TEST_SIGNING_KEY_ID

_STAFF_POOL = TEST_SETTINGS.get_cognito_pool(UserPool.STAFF)
_PA_POOL = TEST_SETTINGS.get_cognito_pool(UserPool.PA)


def _cognito_settings(*, require_amr_mfa: bool = True) -> Settings:
    """Return the test settings, with the check that a token shows a second sign-in factor turned on or off."""
    return TEST_SETTINGS.model_copy(update={'cognito_require_amr_mfa': require_amr_mfa})


def _id_token_claims(**changes: object) -> dict[str, object]:
    """Return the claims of a staff-pool ID token from a password and TOTP sign-in, with ``changes`` applied; a ``None`` value drops the claim.

    ``amr`` is the claim in which Cognito lists how the user signed in: ``pwd`` for a password,
    and ``otp`` and ``mfa`` for a code from an authenticator app (TOTP) as the second factor.
    """
    claims = {
        'sub': str(uuid.uuid4()),
        'email': 'x@x.com',
        'email_verified': True,
        'token_use': 'id',
        'amr': ['pwd', 'otp', 'mfa'],
        'aud': _STAFF_POOL.client_id,
        'iss': _STAFF_POOL.issuer,
    } | changes
    return {name: value for name, value in claims.items() if value is not None}


def _expected_auth_claims(claims: dict[str, object], pool: UserPool) -> AuthClaims:
    """Return what ``_verify_token`` gives for a valid token holding ``claims`` that ``pool`` issued."""
    return AuthClaims(sub=uuid.UUID(str(claims['sub'])), email=str(claims['email']), pool=pool)


def _sign_token(
    claims: dict[str, object],
    private_key: rsa.RSAPrivateKey,
    signing_key_id: str = TEST_SIGNING_KEY_ID,
) -> str:
    return jwt.encode(claims, private_key, algorithm='RS256', headers={'kid': signing_key_id})


def _verify_token_and_return_its_error(
    token: str, jwks: dict, settings: Settings
) -> tuple[int, ErrorCode, list[str]]:
    """Verify ``token`` against the test signing keys and return the status, code, and details of the ``AppError`` it raises."""
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as raised:
            _verify_token(token, settings)
    return raised.value.status_code, raised.value.code, raised.value.details


def test_get_jwks_fetches_url_and_returns_json():
    _get_jwks.cache_clear()
    mock_response = MagicMock()
    mock_response.json.return_value = {'keys': [{'kid': 'abc'}]}
    with patch('licensing_api.auth.httpx.Client') as mock_client_class:
        mock_client_class.return_value.__enter__.return_value.get.return_value = mock_response
        signing_keys = _get_jwks('https://example.com/.well-known/jwks.json')
    _get_jwks.cache_clear()
    mock_response.raise_for_status.assert_called_once()
    assert signing_keys == {'keys': [{'kid': 'abc'}]}


def test_verify_token_invalid_format_raises_401(jwks):
    error = _verify_token_and_return_its_error('not.a.valid.jwt', jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Invalid token format'])


def test_verify_token_unknown_signing_key_raises_401(jwks, signing_private_key):
    token = _sign_token(_id_token_claims(), signing_private_key, signing_key_id='unknown-key')

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Unknown signing key'])


def test_verify_token_wrong_signature_raises_401(jwks):
    """The token names the pool's key but was signed with a different one."""
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = _sign_token(_id_token_claims(), wrong_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Token validation failed'])


@pytest.mark.parametrize(
    'issuer',
    ['https://cognito-idp.us-east-1.amazonaws.com/us-east-1_otherpool', None],
    ids=['another_pool', 'no_issuer'],
)
def test_verify_token_issued_by_neither_pool_raises_401(jwks, signing_private_key, issuer):
    """The signature is valid, so only the issuer claim separates this token from one a pool issued."""
    token = _sign_token(_id_token_claims(iss=issuer), signing_private_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Unknown token issuer'])


@pytest.mark.parametrize(
    ('issuer', 'audience'),
    [
        (_PA_POOL.issuer, _STAFF_POOL.client_id),
        (_STAFF_POOL.issuer, _PA_POOL.client_id),
    ],
    ids=['pa_pool_issuer_with_the_staff_client', 'staff_pool_issuer_with_the_pa_client'],
)
def test_verify_token_from_one_pool_for_the_other_pools_client_raises_401(
    jwks, signing_private_key, issuer, audience
):
    token = _sign_token(_id_token_claims(iss=issuer, aud=audience), signing_private_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Token validation failed'])


def test_verify_token_access_token_raises_401(jwks, signing_private_key):
    token = _sign_token(_id_token_claims(token_use='access'), signing_private_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Expected Cognito ID token'])


def test_verify_token_unverified_email_raises_401(jwks, signing_private_key):
    token = _sign_token(_id_token_claims(email_verified=False), signing_private_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Email is not verified'])


def test_verify_token_with_email_verified_as_the_string_true_raises_401(jwks, signing_private_key):
    """Cognito sends ``email_verified`` as a JSON boolean, so a string is refused."""
    token = _sign_token(_id_token_claims(email_verified='true'), signing_private_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Email is not verified'])


def test_verify_token_returns_the_staff_pool_claims_of_a_password_and_totp_sign_in(
    jwks, signing_private_key
):
    claims = _id_token_claims()

    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        verified = _verify_token(_sign_token(claims, signing_private_key), _cognito_settings())

    assert verified == _expected_auth_claims(claims, UserPool.STAFF)


def test_verify_token_returns_the_pa_pool_claims_of_a_token_the_pa_pool_issued(
    jwks, signing_private_key
):
    claims = _id_token_claims(iss=_PA_POOL.issuer, aud=_PA_POOL.client_id)

    with patch('licensing_api.auth._get_jwks', return_value=jwks) as get_jwks:
        verified = _verify_token(_sign_token(claims, signing_private_key), _cognito_settings())

    assert verified == _expected_auth_claims(claims, UserPool.PA)
    get_jwks.assert_called_once_with(_PA_POOL.jwks_url)


@pytest.mark.parametrize('amr', [['pwd'], None], ids=['password_only', 'no_sign_in_methods'])
def test_verify_token_without_a_second_factor_raises_401_when_totp_is_required(
    jwks, signing_private_key, amr
):
    """``amr`` is the claim in which Cognito lists how the user signed in."""
    token = _sign_token(_id_token_claims(amr=amr), signing_private_key)

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings(require_amr_mfa=True))

    assert error == (401, ErrorCode.MfaRequired, ['Sign-in did not use a second factor'])


def test_verify_token_accepts_a_token_listing_no_sign_in_methods_when_totp_is_not_required(
    jwks, signing_private_key
):
    """The Cognito mock under ``engineering/mocks/cognito`` writes no ``amr`` claim, the list of how the user signed in, into its tokens. The local ``.env`` therefore turns the check for a second factor off."""
    claims = _id_token_claims(amr=None)

    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        verified = _verify_token(
            _sign_token(claims, signing_private_key), _cognito_settings(require_amr_mfa=False)
        )

    assert verified == _expected_auth_claims(claims, UserPool.STAFF)


def test_verify_token_signed_with_hmac_using_the_public_key_raises_401(jwks, signing_private_key):
    """Anyone can read the pool's public key. A token signed with it as a shared secret (HS256) must not pass as one signed with the private key (RS256)."""
    public_pem = signing_private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signing_input = b'.'.join(
        base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b'=')
        for part in (
            {'alg': 'HS256', 'typ': 'JWT', 'kid': TEST_SIGNING_KEY_ID},
            _id_token_claims(),
        )
    )
    signature = base64.urlsafe_b64encode(
        hmac.new(public_pem, signing_input, hashlib.sha256).digest()
    ).rstrip(b'=')
    token = (signing_input + b'.' + signature).decode()

    error = _verify_token_and_return_its_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Token validation failed'])
