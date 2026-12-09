from __future__ import annotations

import logging
from functools import lru_cache
from typing import Annotated
from uuid import UUID

import httpx
import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from licensing_api.config import Settings, get_settings
from licensing_api.errors import AppError, ErrorCode

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer()


class AuthClaims(BaseModel):
    """The claims of a validated Cognito ID token that the API uses: the user's ``sub`` and email."""

    model_config = ConfigDict(from_attributes=True)

    sub: UUID
    email: str


@lru_cache
def _get_jwks(jwks_url: str) -> dict:
    """Fetch the public keys Cognito signs tokens with (its JWKS document), once for each process."""
    with httpx.Client(timeout=10) as client:
        response = client.get(jwks_url)
        response.raise_for_status()
    return response.json()


def _find_signing_key(token: str, settings: Settings) -> dict:
    """Return the user pool's public key that the token's header names, for checking the token's signature.

    Raises a 401 ``AppError`` when the token cannot be read or names a key the pool does not have.
    """
    try:
        unverified_header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as e:
        raise AppError(401, ErrorCode.InvalidToken, ['Invalid token format']) from e

    jwks = _get_jwks(settings.cognito_jwks_url)
    kid = unverified_header.get('kid')
    key = next((k for k in jwks['keys'] if k['kid'] == kid), None)
    if key is None:
        raise AppError(401, ErrorCode.InvalidToken, ['Unknown signing key'])
    return key


def _verify_token(token: str, settings: Settings) -> dict:
    """Check a Cognito ID token's signature, audience, issuer, and sign-in, and return its claims.

    Raises a 401 ``AppError`` when any check fails.
    """
    try:
        claims = jwt.decode(
            token,
            jwt.PyJWK(_find_signing_key(token, settings), algorithm='RS256'),
            algorithms=['RS256'],
            audience=settings.cognito_client_id,
            issuer=settings.cognito_issuer,
        )
    except jwt.PyJWTError as e:
        raise AppError(401, ErrorCode.InvalidToken, ['Token validation failed']) from e

    _check_sign_in(claims, settings)
    return claims


def _check_sign_in(claims: dict, settings: Settings) -> None:
    """Refuse a validly signed token unless it is an ID token for a verified email, signed in with TOTP when required."""
    if claims.get('token_use') != 'id':
        raise AppError(401, ErrorCode.InvalidToken, ['Expected Cognito ID token'])
    # A user row is linked to a Cognito account by email on first sign-in (context.py), so the
    # email must be one Cognito has verified. Cognito sends true; the local mock sends "true".
    if claims.get('email_verified') not in (True, 'true'):
        raise AppError(401, ErrorCode.InvalidToken, ['Email is not verified'])
    # Cognito lists how the user signed in: ["pwd", "otp", "mfa"] after a password and a TOTP code.
    # The pool requires TOTP too; checking here means a pool set up without it is still refused.
    if settings.cognito_require_mfa and 'mfa' not in claims.get('amr', []):
        raise AppError(401, ErrorCode.MfaRequired, ['Sign-in did not use a second factor'])


async def get_auth_claims(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> AuthClaims:
    """Validate the request's bearer token and return the user's ``sub`` and email from it.

    A FastAPI dependency. Raises a 401 ``AppError`` for a missing or invalid token.
    """
    claims = _verify_token(credentials.credentials, settings)
    return AuthClaims.model_validate(claims)
