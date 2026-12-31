from __future__ import annotations

import logging
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

import httpx
import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from licensing_api.config import CognitoPool, Settings, UserPool, get_settings
from licensing_api.errors import AppError, ErrorCode

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer()


class AuthClaims(BaseModel):
    """What the API uses from a validated Cognito ID token: the user's ``sub`` and email, and the pool that issued it."""

    sub: UUID
    email: str
    pool: UserPool


@lru_cache
def _get_jwks(jwks_url: str) -> dict[str, Any]:
    """Fetch the public keys Cognito signs tokens with (its JWKS document), once for each process."""
    with httpx.Client(timeout=10) as client:
        response = client.get(jwks_url)
        response.raise_for_status()
    return response.json()


def _get_issuing_pool(token: str, settings: Settings) -> CognitoPool:
    """Return the pool the token says issued it, before its signature is checked against that pool's keys.

    Raises a 401 ``AppError`` when the token cannot be read or names neither pool.
    """
    try:
        unverified_claims = jwt.decode(token, options={'verify_signature': False})
    except jwt.PyJWTError as e:
        raise AppError(401, ErrorCode.InvalidToken, ['Invalid token format']) from e
    issuer = unverified_claims.get('iss')
    pool = next((p for p in settings.cognito_pools if p.issuer == issuer), None)
    if pool is None:
        raise AppError(401, ErrorCode.InvalidToken, ['Unknown token issuer'])
    return pool


def _find_signing_key(token: str, pool: CognitoPool) -> dict[str, Any]:
    """Return the pool's public key that the token's header names, for checking the token's signature.

    Raises a 401 ``AppError`` when the token names a key the pool does not have.
    """
    kid = jwt.get_unverified_header(token).get('kid')
    key = next((k for k in _get_jwks(pool.jwks_url)['keys'] if k['kid'] == kid), None)
    if key is None:
        raise AppError(401, ErrorCode.InvalidToken, ['Unknown signing key'])
    return key


def _verify_token(token: str, settings: Settings) -> AuthClaims:
    """Check a Cognito ID token's signature, audience, issuer, and sign-in, and return what the API uses from it.

    The token is checked against the pool that issued it, with that pool's keys and web client.
    Raises a 401 ``AppError`` when any check fails.
    """
    pool = _get_issuing_pool(token, settings)
    try:
        claims = jwt.decode(
            token,
            jwt.PyJWK(_find_signing_key(token, pool), algorithm='RS256'),
            algorithms=['RS256'],
            audience=pool.client_id,
            issuer=pool.issuer,
        )
    except jwt.PyJWTError as e:
        raise AppError(401, ErrorCode.InvalidToken, ['Token validation failed']) from e

    _require_id_token_for_verified_email_with_second_factor(claims, settings)
    return AuthClaims.model_validate({**claims, 'pool': pool.kind})


def _require_id_token_for_verified_email_with_second_factor(
    claims: dict[str, Any], settings: Settings
) -> None:
    """Raise a 401 ``AppError`` unless ``claims`` are those of an ID token for a verified email.

    ``claims`` are the contents of a token whose signature has been checked. When the settings
    require a second factor, the sign-in must also have used an authenticator app code.
    """
    if claims.get('token_use') != 'id':
        raise AppError(401, ErrorCode.InvalidToken, ['Expected Cognito ID token'])
    # A user row is linked to a Cognito account by email on first sign-in (context.py), so the
    # email must be one Cognito has verified. Cognito sends the claim as a JSON boolean.
    if claims.get('email_verified') is not True:
        raise AppError(401, ErrorCode.InvalidToken, ['Email is not verified'])
    # Cognito lists how the user signed in: ["pwd", "otp", "mfa"] after a password and an
    # authenticator app code. The pool requires the code too; checking here means a pool set up
    # without that requirement is still refused.
    if settings.cognito_require_amr_mfa and 'mfa' not in claims.get('amr', []):
        raise AppError(401, ErrorCode.MfaRequired, ['Sign-in did not use a second factor'])


async def get_auth_claims(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthClaims:
    """Validate the request's bearer token and return the user's ``sub``, email, and pool from it.

    A FastAPI dependency. Raises a 401 ``AppError`` for a missing or invalid token.
    """
    return _verify_token(credentials.credentials, settings)
