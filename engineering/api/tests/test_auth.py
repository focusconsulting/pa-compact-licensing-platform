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


def _settings(*, require_mfa: bool = True):
    s = MagicMock()
    s.cognito_client_id = _TEST_CLIENT_ID
    s.cognito_issuer = _TEST_ISSUER
    s.cognito_require_mfa = require_mfa
    return s


def _claims(**changes: object) -> dict:
    """The claims of an ID token from a TOTP sign-in, with ``changes`` applied; a ``None`` value drops the claim."""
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


def _sign(claims: dict, key, kid: str = _TEST_KID) -> str:
    return jwt.encode(claims, key, algorithm='RS256', headers={'kid': kid})


# ── _get_jwks ────────────────────────────────────────────────────────────────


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


# ── _verify_token ────────────────────────────────────────────────────────────


def test_verify_token_invalid_format_raises_401():
    """Malformed JWT string → PyJWTError at header parse → AppError 401 InvalidToken."""
    with pytest.raises(AppError) as exc:
        _verify_token('not.a.valid.jwt', _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.InvalidToken
    assert 'Invalid token format' in exc.value.details


def test_verify_token_unknown_signing_key_raises_401(jwks, _private_key):
    """Token kid not in JWKS → AppError 401 InvalidToken."""
    token = _sign(_claims(), _private_key, kid='unknown-kid')
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.InvalidToken
    assert 'Unknown signing key' in exc.value.details


def test_verify_token_wrong_signature_raises_401(jwks):
    """Correct kid, signed by a different key → jwt.decode raises PyJWTError."""
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = _sign(_claims(), wrong_key)
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.InvalidToken
    assert 'Token validation failed' in exc.value.details


@pytest.mark.parametrize(
    'issuer',
    ['https://cognito-idp.us-east-1.amazonaws.com/us-east-1_otherpool', None],
    ids=['another pool', 'no issuer'],
)
def test_verify_token_from_another_issuer_raises_401(jwks, _private_key, issuer):
    """A token that does not name this pool as its issuer is refused, even when its signature checks out."""
    token = _sign(_claims(iss=issuer), _private_key)
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.InvalidToken
    assert 'Token validation failed' in exc.value.details


def test_verify_token_wrong_token_use_raises_401(jwks, _private_key):
    """A token whose ``token_use`` claim is ``access``, not ``id``, is refused with 401 InvalidToken."""
    token = _sign(_claims(token_use='access'), _private_key)
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.InvalidToken
    assert 'Expected Cognito ID token' in exc.value.details


def test_verify_token_unverified_email_raises_401(jwks, _private_key):
    """An ID token for an email address Cognito has not verified is refused with 401 InvalidToken."""
    token = _sign(_claims(email_verified=False), _private_key)
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.InvalidToken
    assert 'Email is not verified' in exc.value.details


def test_verify_token_accepts_a_totp_sign_in(jwks, _private_key):
    """An ID token from a password and TOTP sign-in, for this pool and app, is accepted."""
    claims = _claims()
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        assert _verify_token(_sign(claims, _private_key), _settings()) == claims


@pytest.mark.parametrize('amr', [['pwd'], None], ids=['password only', 'no sign-in methods'])
def test_verify_token_without_a_second_factor_raises_401(jwks, _private_key, amr):
    """When TOTP is required, a token that does not show a second factor is refused with 401 MfaRequired."""
    token = _sign(_claims(amr=amr), _private_key)
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert exc.value.code == ErrorCode.MfaRequired


def test_verify_token_without_a_second_factor_is_accepted_when_not_required(jwks, _private_key):
    """With TOTP not required, as for the local Cognito mock, a password-only token is accepted."""
    token = _sign(_claims(amr=None), _private_key)
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        assert _verify_token(token, _settings(require_mfa=False))['email'] == 'x@x.com'


def test_verify_token_rejects_hmac_signed_with_the_public_key(jwks, _private_key):
    """Algorithm confusion: an HS256 token keyed with the RSA public key must not verify."""
    public_pem = _private_key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    signing_input = b'.'.join(
        base64.urlsafe_b64encode(json.dumps(part).encode()).rstrip(b'=')
        for part in ({'alg': 'HS256', 'typ': 'JWT', 'kid': _TEST_KID}, _claims())
    )
    signature = base64.urlsafe_b64encode(
        hmac.new(public_pem, signing_input, hashlib.sha256).digest()
    ).rstrip(b'=')
    token = (signing_input + b'.' + signature).decode()
    with patch('licensing_api.auth._get_jwks', return_value=jwks):
        with pytest.raises(AppError) as exc:
            _verify_token(token, _settings())
    assert exc.value.status_code == 401
    assert 'Token validation failed' in exc.value.details
