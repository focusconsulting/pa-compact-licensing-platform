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

from licensing_api.auth import _get_jwks, _verify_token
from licensing_api.errors import AppError, ErrorCode

_TEST_CLIENT_ID = 'test-client-id'
_TEST_KID = 'test-key-1'
_TEST_ISSUER = 'https://cognito-idp.us-east-1.amazonaws.com/us-east-1_testpool'


def _cognito_settings(*, require_amr_mfa: bool = True) -> MagicMock:
    """Stand in for ``Settings`` with the Cognito values ``_verify_token`` reads."""
    settings = MagicMock()
    settings.cognito_client_id = _TEST_CLIENT_ID
    settings.cognito_issuer = _TEST_ISSUER
    settings.cognito_require_amr_mfa = require_amr_mfa
    return settings


def _id_token_claims(**changes: object) -> dict[str, object]:
    """Return the claims of an ID token from a password and TOTP sign-in, with ``changes`` applied; a ``None`` value drops the claim."""
    claims = {
        'sub': str(uuid.uuid4()),
        'email': 'x@x.com',
        'email_verified': True,
        'token_use': 'id',
        'amr': ['pwd', 'otp', 'mfa'],
        'aud': _TEST_CLIENT_ID,
        'iss': _TEST_ISSUER,
    } | changes
    return {name: value for name, value in claims.items() if value is not None}


def _sign_token(claims: dict[str, object], key: rsa.RSAPrivateKey, kid: str = _TEST_KID) -> str:
    return jwt.encode(claims, key, algorithm='RS256', headers={'kid': kid})


def _verify_token_error(
    token: str, jwks: dict, settings: MagicMock
) -> tuple[int, ErrorCode, list[str]]:
    """Verify ``token`` against the test signing keys and return the status, code, and details of the ``AppError`` it raises."""
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as raised:
            _verify_token(token, settings)
    return raised.value.status_code, raised.value.code, raised.value.details


def test_get_jwks_fetches_url_and_returns_json():
    _get_jwks.cache_clear()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {'keys': [{'kid': 'abc'}]}
    with patch('licensing_api.auth.httpx.Client') as mock_cls:
        mock_cls.return_value.__enter__.return_value.get.return_value = mock_resp
        result = _get_jwks('https://example.com/.well-known/jwks.json')
    _get_jwks.cache_clear()
    mock_resp.raise_for_status.assert_called_once()
    assert result == {'keys': [{'kid': 'abc'}]}


def test_verify_token_invalid_format_raises_401(jwks):
    error = _verify_token_error('not.a.valid.jwt', jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Invalid token format'])


def test_verify_token_unknown_signing_key_raises_401(jwks, _private_key):
    token = _sign_token(_id_token_claims(), _private_key, kid='unknown-kid')

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Unknown signing key'])


def test_verify_token_wrong_signature_raises_401(jwks):
    """The token names the pool's key but was signed with a different one."""
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = _sign_token(_id_token_claims(), wrong_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Token validation failed'])


@pytest.mark.parametrize(
    'issuer',
    ['https://cognito-idp.us-east-1.amazonaws.com/us-east-1_otherpool', None],
    ids=['another pool', 'no issuer'],
)
def test_verify_token_not_issued_by_this_pool_raises_401(jwks, _private_key, issuer):
    """The signature is valid, so only the issuer claim separates this token from one the pool issued."""
    token = _sign_token(_id_token_claims(iss=issuer), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Token validation failed'])


def test_verify_token_access_token_raises_401(jwks, _private_key):
    token = _sign_token(_id_token_claims(token_use='access'), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Expected Cognito ID token'])


def test_verify_token_unverified_email_raises_401(jwks, _private_key):
    token = _sign_token(_id_token_claims(email_verified=False), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Email is not verified'])


def test_verify_token_with_email_verified_as_the_string_true_raises_401(jwks, _private_key):
    """Cognito sends ``email_verified`` as a JSON boolean, so a string is refused."""
    token = _sign_token(_id_token_claims(email_verified='true'), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Email is not verified'])


def test_verify_token_returns_the_claims_of_a_password_and_totp_sign_in(jwks, _private_key):
    claims = _id_token_claims(amr=['pwd', 'otp', 'mfa'])

    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        assert _verify_token(_sign_token(claims, _private_key), _cognito_settings()) == claims


@pytest.mark.parametrize('amr', [['pwd'], None], ids=['password only', 'no sign-in methods'])
def test_verify_token_without_a_second_factor_raises_401_when_totp_is_required(
    jwks, _private_key, amr
):
    """``amr`` is the claim in which Cognito lists how the user signed in."""
    token = _sign_token(_id_token_claims(amr=amr), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings(require_amr_mfa=True))

    assert error == (401, ErrorCode.MfaRequired, ['Sign-in did not use a second factor'])


def test_verify_token_accepts_a_token_without_amr_when_the_amr_check_is_off(jwks, _private_key):
    """The local Cognito writes no `amr` into its tokens, so the local `.env` turns the check off."""
    claims = _id_token_claims(amr=None)

    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        verified = _verify_token(
            _sign_token(claims, _private_key), _cognito_settings(require_amr_mfa=False)
        )

    assert verified == claims


def test_verify_token_signed_with_hmac_using_the_public_key_raises_401(jwks, _private_key):
    """Anyone can read the pool's public key. A token signed with it as a shared secret (HS256) must not pass as one signed with the private key (RS256)."""
    public_pem = _private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signing_input = b'.'.join(
        base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b'=')
        for part in ({'alg': 'HS256', 'typ': 'JWT', 'kid': _TEST_KID}, _id_token_claims())
    )
    signature = base64.urlsafe_b64encode(
        hmac.new(public_pem, signing_input, hashlib.sha256).digest()
    ).rstrip(b'=')
    token = (signing_input + b'.' + signature).decode()

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Token validation failed'])
