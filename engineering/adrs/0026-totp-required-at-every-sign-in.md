---
category: architecture
status: proposed
date: 2026-12-07
---

# ADR-0026: TOTP Required at Every Sign-in

## Status

Proposed. Amends [ADR-0025](0025-local-totp-against-the-staging-pool.md). Amended by [ADR-0028](0028-floci-as-the-local-cognito.md): the setting is now `COGNITO_REQUIRE_AMR_MFA`.

## Date

2026-12-07

## Context

SCRUM-104 requires a second factor at every sign-in, for PAs, state staff,
and Commission staff alike (F-04, D4). The client already answers Cognito's
TOTP challenges: enrolment with a QR code, then a code at each sign-in.
Requiring them is left to the pool and the API.

The API verifies every request's Cognito ID token itself
([ADR-0018](0018-pyjwt-for-cognito-token-verification.md)). A token from
a TOTP sign-in has `amr` (authentication methods) set to
`["pwd", "otp", "mfa"]`. Cognito documents `amr` as rolling out gradually,
so whether a pool issues it has to be checked against the pool.

The local Cognito mock cannot sign in with TOTP, and its tokens carry no
`amr` (ADR-0025). Its tokens' `iss` is `http://0.0.0.0:9229/<pool>` by
default, not the address the API reaches it at.

## Decision

1. **The pool requires TOTP.** `mfa_configuration = "ON"` with software
   tokens only. A user without an authenticator app enrols at their next
   sign-in. The web client's `auth_session_validity` is 15 minutes, the
   most Cognito allows, so a new user has time to install an app.
2. **The API refuses a token without `mfa` in `amr`**, with
   `401 MFA_REQUIRED`. The pool setting alone would leave the API trusting
   any validly signed token. The check keeps the API the authority
   (constitution Principle II).
3. **The API checks `iss`** against the pool it verifies keys from, under
   the configured Cognito endpoint as the JWKS URL is.
4. **One setting turns the `amr` check off, for the local mock only.**
   `COGNITO_REQUIRE_MFA` defaults to on. Only `engineering/api/.env.example`
   turns it off, and `just cognito-env` turns it back on for
   `just up staging`. This is an exception to Principle IV (no fake
   switches).
5. **The mock issues tokens with the API's issuer.** Its image writes
   cognito-local's `TokenConfig.IssuerDomain` from `ISSUER_DOMAIN`, which
   Docker Compose builds from `COGNITO_HOST` and `COGNITO_PORT`.

## Pros and cons

### A setting that turns the check off locally (chosen)

- Good: about ten lines. Local sign-in and the end-to-end tests are
  unchanged.
- Good: deployed environments set nothing. A deploy that leaves the
  setting out still requires TOTP, and the pool requires it regardless.
- Bad: a code path that differs by configuration, which Principle IV
  forbids without an ADR. A deployed task given the local value would
  trust a token without a second factor. The pool still demands TOTP
  before it issues one.

### The mock issues `amr`

A pre-token-generation trigger in cognito-local, served by a local
Lambda stand-in, adds `amr` to every token.

- Good: no exception to Principle IV.
- Bad: a new local service. Every local token claims a second factor
  that never happened, so the API's check proves nothing locally either.

### The pool setting alone

- Good: no API change and no exception.
- Bad: the API no longer checks the second factor itself. A pool
  misconfigured to `OPTIONAL` or `OFF` would go unnoticed.

## Consequences

- Before this reaches staging, a staging user enrolled in TOTP signs in
  with `just up staging` to confirm staging's tokens carry `amr`. If they
  do not, the API's check would refuse every user, and this decision is
  revisited.
- A developer whose `engineering/api/.env` predates this change adds
  `COGNITO_REQUIRE_MFA='false'` to it, or every local sign-in gets
  `401 MFA_REQUIRED`.
- The client has no handling of its own for `MFA_REQUIRED`. A user meets
  it only when the pool and the API disagree, as they would if a pool
  issued no `amr`.
- The PA pool (SCRUM-106) is created the same way.

## Related

- [ADR-0025](0025-local-totp-against-the-staging-pool.md): local TOTP
  sign-in against the staging pool; its consequence about `amr` is
  settled here.
- [ADR-0018](0018-pyjwt-for-cognito-token-verification.md): how the API
  verifies tokens.
- Constitution Principles II and IV.
- SCRUM-104.
