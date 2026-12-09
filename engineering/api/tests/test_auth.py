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


def _cognito_settings() -> MagicMock:
    """Stand in for ``Settings`` with the Cognito values ``_verify_token`` reads."""
    settings = MagicMock()
    settings.cognito_client_id = _TEST_CLIENT_ID
    return settings


def _id_token_claims(**changes: object) -> dict[str, object]:
    """Return the claims of an ID token for a verified email, with ``changes`` applied; a ``None`` value drops the claim."""
    claims = {
        'sub': str(uuid.uuid4()),
        'email': 'x@x.com',
        'email_verified': True,
        'token_use': 'id',
        'aud': _TEST_CLIENT_ID,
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


def test_verify_token_access_token_raises_401(jwks, _private_key):
    token = _sign_token(_id_token_claims(token_use='access'), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Expected Cognito ID token'])


def test_verify_token_unverified_email_raises_401(jwks, _private_key):
    token = _sign_token(_id_token_claims(email_verified=False), _private_key)

    error = _verify_token_error(token, jwks, _cognito_settings())

    assert error == (401, ErrorCode.InvalidToken, ['Email is not verified'])


def test_verify_token_returns_the_claims_when_email_verified_is_the_string_true(jwks, _private_key):
    """Cognito sends ``email_verified`` as a boolean; the local Cognito mock sends the string."""
    claims = _id_token_claims(email_verified='true')

    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        assert _verify_token(_sign_token(claims, _private_key), _cognito_settings()) == claims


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
