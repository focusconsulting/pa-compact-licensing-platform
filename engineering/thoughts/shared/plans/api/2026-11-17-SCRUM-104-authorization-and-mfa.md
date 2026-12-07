# Roles, Per-State Permissions, and Two-Factor Sign-In Plan

## Overview

SCRUM-104 makes the API enforce the permission matrix SCRUM-103 agreed, and requires TOTP for every sign-in. The work ships as stacked pull requests. The first enforces authorisation. The others add TOTP in an order that never leaves sign-in broken: the client and the local mock learn the challenge before the pool and the API require it.

## Related

- Jira: SCRUM-104 (epic SCRUM-92); builds on SCRUM-103 and SCRUM-79; consumers SCRUM-105, SCRUM-106, SCRUM-116, SCRUM-133
- Spec: [`mvp-ticket-breakdown.md` F-04 and D4/D5](../../../../../product/backlog/mvp-ticket-breakdown.md)
- Flows: [FLOW-01](../../../../../product/context/flows/01-end-to-end-privilege-issuance.md)
- Rules: Rule 4 §4.5 (confidentiality), §4.6(a) (state access)
- ADRs: [ADR-0009](../../../../adrs/0009-route-authorization-and-change-context.md), [ADR-0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md), [ADR-0010](../../../../adrs/0010-local-sign-in-uses-password-auth.md), [ADR-0018](../../../../adrs/0018-pyjwt-for-cognito-token-verification.md)
- Area: api, client, infrastructure, mocks

## Decisions (2026-11-16)

1. Authorisation ships first; TOTP follows in stacked PRs under this ticket.
2. The branch stacks on SCRUM-103 (#193) and retargets to `main` when it merges.
3. A grant outside what the role may be granted (`GRANTABLE`) matches nothing. Without this, a stray `{"KS": ["compact_admin"]}` would pass `/commission` routes.
4. `has_submitted_privilege_request_to` keys on `submitted_at`, not status: FLOW-06 lets an unpaid request be withdrawn, and the state never received it. ADR-0021 and the contract are corrected.
5. The API asserts MFA from the ID token's `amr` claim (Cognito: `["pwd", "otp", "mfa"]` for a TOTP sign-in). Cognito documents `amr` as rolling out gradually, so the pools also set `mfa_configuration = "ON"`.

## PR 1: enforce the matrix

Merged in #237.

- `licensing_api/permissions.py`: `require` checks standing for a `state_param` route; `held_permissions` reads `*` grants when no state is named; `GRANTABLE` limits grants per role.
- `licensing_api/repo/scope.py`: `has_applied_through`, `has_submitted_privilege_request_to`, `holds_license_in`, `related_to`.
- `tests/test_permissions.py`: the role × endpoint test, driven from the matrix in `roles-and-permissions.md`; standing; Commission grants; a permission change and a deactivation take effect on the next request.
- `tests/test_scope.py`: each predicate, including drafts, unpaid requests, and persistence after withdrawal.
- Docs: the `require` contract, the grant rule, and the `has_submitted_privilege_request_to` wording.

### Success criteria

- [x] `just lint`, `just test-coverage` at 100%
- [x] Removing the standing check fails the matrix test

## PR 2: the client answers TOTP challenges

Branch `feature/SCRUM-104-totp-client` (#240), against `main` now PR 1 has merged.

- `client/src/lib/auth.ts`: one set of challenge callbacks serves `signIn` and `completeNewPassword`, so a new user goes from setting a password straight to enrolment. `mfaSetup` associates a software token and resolves with its secret; `verifyTotpSetup` confirms the first code; `answerTotp` answers `totpRequired`; `totpUri` builds the `otpauth://` link.
- `AuthContext`: `completeNewPassword` returns the next step; `verifyTotpSetup` and `answerTotp` sign the user in.
- Login page: an enrolment step (a QR code of the `otpauth://` URI, the link itself, and the setup key grouped in fours) and a code step.

These steps stay inert while the pool has MFA off.

The QR code uses `qrcode.react` ([ADR-0024](../../../../adrs/0024-qrcode-react-for-totp-enrolment.md)); the PR names it for the Commission's consent (SOW §7.5).

### Success criteria

- [x] `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm test:coverage` at 100%

## PR 3: try TOTP locally against the staging pool

Branch `feature/SCRUM-104-local-totp` (#241), against `main` now PR 2 has merged.

No emulator both enrols an authenticator app at sign-in and issues `amr` (cognito-local refuses `AssociateSoftwareToken` with a session; see ADR-0025). Decision (2026-11-17): local sign-in stays on cognito-local with password auth and no TOTP, and `just up staging` points the local API, Worker, and client at staging's real pool.

- `engineering/infrastructure/justfile`: `cognito-env <env>` prints the Cognito settings from the app component's outputs.
- Root `justfile`: `up` takes an optional environment and exports those settings before starting the apps.
- ADR-0025, which amends ADR-0010; the README and the mock's README.

### Success criteria

- [x] A failed `cognito-env` stops `just up staging` before anything starts
- [x] Exported settings override the `.env` files for `uv run`, uvicorn, and Next.js
- [x] `just up staging` signs in against staging (needs AWS credentials for staging)

## Part 4: require TOTP

Ships in PR 3 (#241), so `just up staging` tries the whole TOTP sign-in, from the pool to the API, before it merges (decision, 2026-12-07).

- `iac/components/app/opentofu/cognito.tf`: `mfa_configuration = "ON"` with `software_token_mfa_configuration`. The PA pool (SCRUM-106) is created the same way.
- `cognito.tf`: set the web client's `auth_session_validity` to 15 minutes (Cognito's default is 3), so a new user has time to install an authenticator app and scan the code before the sign-in session lapses. Part 2 sends the user back to sign in when it does.
- `licensing_api/auth.py`: refuse a token whose `amr` lacks `mfa` with `401 MFA_REQUIRED`, and check `iss`.
- ADR-0026: TOTP everywhere, asserted from `amr`.
- AC: a token without the MFA claim gets 401.
- First, with `just up staging` and a staging user enrolled in TOTP, check that staging's ID token carries `amr` (decision, 2026-11-17). If it doesn't, the check falls back to the pool's MFA setting.

Decision (2026-12-07): local sign-in against the mock keeps working through `COGNITO_REQUIRE_MFA`, which defaults to on; only `.env.example` turns it off, and `just cognito-env` turns it back on for `just up staging`. This is ADR-0026's exception to Principle IV. Checking `iss` needs the mock's tokens to carry the address the API reaches it at, so the mock's image sets cognito-local's issuer domain from `ISSUER_DOMAIN`, which Compose builds from `COGNITO_HOST` and `COGNITO_PORT`.

### Success criteria

- [x] `just lint`, `just test-coverage` at 100%; client lint, `tsc`, and tests; infrastructure `just check`
- [x] A token from the local mock passes the issuer check, and is refused with `MFA_REQUIRED` when the check is on
- [x] `just up staging` with a staging user enrolled in TOTP: the ID token carries `amr` with `mfa` (needs AWS credentials for staging)
- [x] `just plan app staging` updates the pool and client in place, with no replacement
- [x] Manually test part 2's enrolment and code steps against staging

## What We're NOT Doing

- Staff provisioning and `reset-mfa` (SCRUM-105); PA registration and the PA pool (SCRUM-106).
- Rescoping documents with `related_to`: `visible_to_state` counts the states told about a PA (FLOW-07), which is a different question. That is a follow-up ticket.

## Security impact

Every field tier is affected, because standing and grants decide who reaches any state's records. The change only narrows access. Commission users lose `/states/{st}` routes; they use `/commission` instead, as ADR-0021 decided, and no Commission client screen calls a state route today. Grants the role may not hold stop counting. The risk is over-narrowing, and the matrix test covers each role against every route family.
