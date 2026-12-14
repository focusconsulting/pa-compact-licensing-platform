# PA Registration, Sign-in, and Idle Sign-out Plan

## Overview

SCRUM-106 lets a PA create their own account, confirm their email, set up an authenticator app, and sign in, on a Cognito user pool of their own. Staff keep the admin-created pool. A PA's first signed-in request creates their `users` and `practitioners` rows and emits `practitioner.registered`, which already sends the welcome email. Signed-in pages sign everyone, PA and staff, out after 10 minutes idle, with a 30-second warning, and the API refuses the expired token. Creating an account and resetting a password never say whether an email is already registered.

The work ships as six stacked pull requests: infrastructure, API, PA sign-in, account creation, idle sign-out, and end-to-end tests. Each merges on its own and leaves sign-in working.

The branch `feature/SCRUM-106-pa-registration-sign-in` starts from `feature/SCRUM-243-floci-local-cognito`, which replaces cognito-local with Floci as the local Cognito; PR 2 extends Floci's startup script and the end-to-end tests build on its TOTP fixtures. SCRUM-105's reset route and Worker handlers, which PR 2 also extends, are on `main`. The branch rebases onto `main` when SCRUM-243 merges.

## Related

- **Spec**: U-01 in [`mvp-ticket-breakdown.md`](../../../../../product/backlog/mvp-ticket-breakdown.md) (§ U-01, line 328); epic 5 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md) (line 184); the SCRUM-102 wireframe handoff (Jira comment on SCRUM-106: frames A2, AC1–AC3, C7b, A3p, A6p, FP1, FP2, A3r, LA1, IS1)
- **Flows**: [FLOW-01](../../../../../product/context/flows/01-end-to-end-privilege-issuance.md) Phase 0 (account); [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md) (`practitioner.registered`)
- **Compact rules**: none encoded. Self-signup follows from the SQL being the sole eligibility authority (FLOW-01, "How the PA gets an account").
- **Reference**: [CompactConnect crosswalk](../../../../../product/context/reference/compactconnect-crosswalk.md) §3.1 (landing, register, login, session) and §8
- **Decisions**: D4 (a second pool for PAs, TOTP for all); §5.1 defers self-service authenticator recovery
- Jira: SCRUM-106 (epic SCRUM-169, relates SCRUM-92); blocked by SCRUM-104, SCRUM-87 (done); blocks SCRUM-107
- ADRs: [0009](../../../../adrs/0009-route-authorization-and-change-context.md) (amended), [0010](../../../../adrs/0010-local-sign-in-uses-password-auth.md) (superseded by 0028), [0018](../../../../adrs/0018-pyjwt-for-cognito-token-verification.md), [0020](../../../../adrs/0020-development-only-sign-in-list.md), [0024](../../../../adrs/0024-qrcode-react-for-totp-enrolment.md), [0025](../../../../adrs/0025-local-totp-against-the-staging-pool.md), [0026](../../../../adrs/0026-totp-required-at-every-sign-in.md), [0027](../../../../adrs/0027-pycognito-for-command-line-sign-in.md), [0028](../../../../adrs/0028-floci-as-the-local-cognito.md) (on the SCRUM-243 branch: Floci as the local Cognito; supersedes 0010, amends 0025 and 0026); new ADR-0029 (PR 2) and ADR-0030 (PR 5)
- **Area**: cross-cutting (infrastructure, api, mocks, client, e2e, docs)

## Decisions (2026-12-11)

1. **The browser calls Cognito's `SignUp` directly.** On `UsernameExistsException` the client asks Cognito to resend the confirmation code, ignores the outcome, and shows the same "Confirm your email address" page as for a new account. The UI never says whether an email is registered. Someone calling Cognito's API directly can still find out, which is accepted: no password passes through the API, and no request calls Cognito.
2. **Forgot-password and confirm-code are neutral at Cognito too.** Both pools' web clients set `prevent_user_existence_errors` to `ENABLED`, so `ForgotPassword`, `ConfirmForgotPassword`, `ConfirmSignUp`, and sign-in answer an unknown email the way they answer a wrong code or password. Floci ignores that setting and answers an unknown email with `UserNotFoundException` (checked 2026-12-14), so the client also treats `UserNotFoundException` from those calls as it treats success or a wrong code. Cognito never returns it with the setting on, so the client behaves the same against both.
3. **Idle time is enforced by token lifetime.** Both web clients issue ID and access tokens valid for 10 minutes. The client refreshes the session only while the person is active. At 9 minutes 30 seconds idle it shows "Are you still there?". At 10 minutes it signs out and revokes the refresh token. A request after 10 idle minutes carries an expired token, and the API's existing expiry check refuses it with `401`. No session table, and no write per request.
4. **Idle sign-out applies to everyone**, staff and PAs: one timer in the app shell (frame IS1 is "on any signed-in page").
5. **The pool decides the role.** A token from the PA pool can only be a `licensee`; a token from the staff pool can never be one. A PA-pool token with no user creates one; a staff-pool token with no user stays `403 USER_NOT_FOUND`.
6. **The first signed-in request creates the PA**, in `get_current_user`, the dependency ADR-0009 already uses to link a new staff account, so it does not depend on which route the client calls first. One transaction: the `users` row, the `practitioners` row, its history row, and `practitioner.registered`.
7. **`just user reset-mfa` covers PAs.** SCRUM-105 deferred it to this ticket. The Commission's reset route accepts a `licensee`, and the Worker removes the authenticator in the PA pool.
8. **Self-signup is the per-environment tfvar `pa_self_signup_enabled`**, with no default, as every environment choice in the module is. Off, the PA pool is admin-create-only and Cognito refuses `SignUp`; the client shows "Creating an account is not open yet." There are no `prod` files yet; when they are added, the value is `false` outside the live operations test window.
9. **The end-to-end test covers the whole journey, TOTP enrolment included.** Floci asks a new PA to set up an authenticator (ADR-0028). Playwright reads the emailed code from Floci's email emulation (`GET /_aws/ses`) and answers enrolment with SCRUM-243's `authenticatorCodeForKey`. Only the `amr` claim, which Floci does not issue, is left to staging (`just up staging`).
10. **The local PA pool is a second pool in Floci, created by SCRUM-243's startup script.** Its ID is `local_pa`, with one underscore: the browser's SRP sign-in fails against Floci for an ID with two. Floci's `ConfirmSignUp` sets `email_verified`, as Cognito does, and `ResendConfirmationCode`, `ForgotPassword`, `ConfirmForgotPassword`, `RevokeToken`, the password policy, and 10-minute tokens all behave as Cognito does (checked 2026-12-14). Codes are random and read from `GET /_aws/ses`, in the wording of the pool's verification message. Floci does not refuse `SignUp` on an admin-create-only pool, so the "not open yet" path is covered by unit tests and checked on a deployed pool.

## Constitution Check

- **I.** Token checks stay in `auth.py`, user lookup in `context.py`, queries in `repo/`. New settings in `config.py` and `.env.example`. No new dependency: the client already has `amazon-cognito-identity-js` and `qrcode.react`.
- **II.** The API decides who a token belongs to and what role it may have (decision 5). The client's idle timer and neutral copy are convenience; the token's expiry and the pool check are the rule.
- **III.** API changes are tested through the endpoints against Postgres with tokens minted for each pool. Client at 100% with Vitest. The pool → role check is tested from both sides.
- **IV.** No fake switches. The local PA pool is a second pool in Floci, reached through the same SDK calls and settings as AWS. `COGNITO_REQUIRE_AMR_MFA` (ADR-0026, renamed by ADR-0028) covers both pools; no new exception. Treating `UserNotFoundException` as a neutral reply (decision 2) is not a switch: the same code runs everywhere, and Cognito never takes that branch.
- **V.** Playwright covers the PA journey with an error path (a wrong code, then the right one), the staff/PA entry separation, and idle sign-out; every page visited is scanned with axe (PR 6). Test titles in plain language.
- **VI.** The first-sign-in write is one transaction with a history row and an event; the welcome email is sent by the Worker. The PA authenticator reset reuses SCRUM-105's route → audit row → event → Worker path. No request calls Cognito.
- **VII.** Least privilege: the Worker gets `AdminDeleteSoftwareToken` only on the PA pool (it never creates PA users). Both pools' deployed web clients allow SRP and refresh only (the local clients also allow password sign-in, for the startup script and the staff tool; ADR-0028). Self-signup is off unless an environment turns it on. The PA pool is behind the regional WAF's sign-in rate limit like the staff pool.
- **VIII.** First sign-in logs `practitioner registered` with the practitioner's id; a log metric filter counts registrations. The PA pool gets the same WAF rate-limit alarm as the staff pool.
- **IX.** This plan links U-01, FLOW-01, and FLOW-07. ADR-0029 and ADR-0030 carry the links forward.
- **X.** Every page from USWDS components through `@trussworks/react-uswds`; strings in a new `auth` i18n namespace (today's login strings are hard-coded and move into it). The idle warning uses the existing `ConfirmModal`. Every new component has a story.
- **XI.** Docstrings and JSDoc; `engineering/docs/security/infrastructure.md` (sign-in, idle sign-out, rate limits), `roles-and-permissions.md` (the pool rule), `staff-accounts.md` (resetting a PA), `architecture.md` (two pools), the Cognito mock's README.
- **XII.** New settings in both `.env.example` files with working local values; `just infra` starts Floci with both pools; documented commands run.
- **XIII.** Not applicable: no calendar dates or day counts. Token lifetimes are durations Cognito enforces.
- **XIV.** No migration.
- **XV.** Six pull requests, each estimated under 600 lines of production code.

## Current State Analysis

### Infrastructure (`engineering/infrastructure/iac/components/app/opentofu/`)

- One pool, `aws_cognito_user_pool.main` (`cognito.tf:36-86`): admin-create only, SES sender, `mfa_configuration = "ON"` with software tokens, 12-character password policy.
- One web client, `aws_cognito_user_pool_client.web` (`cognito.tf:88-110`): SRP and refresh only, `auth_session_validity = 15`. Token validity, `prevent_user_existence_errors`, and `enable_token_revocation` are unset, so Cognito's defaults apply (60-minute ID and access tokens, 30-day refresh tokens).
- Each of these names only `main`: the SES identity policy's `aws:SourceArn` (`ses.tf:45`), the regional WAF association (`waf.tf:222-225`), and the Worker's Cognito policy (`cognito.tf:114-130`).
- Pool ids reach the API and Worker through the `${env}-cognito-config` secret (`secrets.tf:11-19`, write-only, versioned), read in `ecs.tf:196-205` and `worker.tf:38-39`. The client build gets them from `tofu output` in `just deploy` (`infrastructure/justfile:47-49`), which sets every `NEXT_PUBLIC_*` explicitly; `just cognito-env` prints the same for `just up <env>` (`justfile:55-77`).
- Per-environment choices are `variables.tf` booleans with no default, set in each `app.tfvars` (`site_password_protected`, `cloudtrail_management_events`). There are `staging` and `example` environments, no `prod`.
- Metrics come from log metric filters (`alerting.tf:160`).

### API (`engineering/api/licensing_api/`)

- `auth.py:58-75` verifies a token against one JWKS, one audience, and one issuer. `_check_sign_in` (`:78-89`) requires an ID token, `email_verified`, and `mfa` in `amr` when `cognito_require_amr_mfa`. `AuthClaims` (`:22-28`) holds `sub` and `email`.
- `config.py:28-35,95-106`: one pool id, client id, region, endpoint; `cognito_issuer` and `cognito_jwks_url` derive from them.
- `context.py:39-66` `get_current_user`: finds the user by `sub`, else links an active row with the token's email and no `sub`. It never creates a user.
- `users.role` CHECK allows `licensee` with no `state_code` (`20261007_090000_data_model_shared_roots.sql:55-60`). `repo/user.py:101-127` `create_user` exists.
- A `practitioners` row needs only `user_id` and `created_by` (`20261007_100000_data_model_core_entities_a.sql:58-137`); `write_history(session, ctx, entity, before=None)` records a new row (`repo/history.py:195-239`).
- `EventType.PRACTITIONER_REGISTERED` exists (`repo/domain_event.py:24`); nothing emits it. Its handler `notifications.send_welcome` (`notifications/applications.py:43-51`) mails the sign-in address when there is no correspondence email, and the template does not use a name.
- `identity.py`: `IdentityProvider` for one pool, built by `create_identity_provider(settings)` (`:126-138`); `accounts.py` handlers take that one provider; `worker.py:61` builds it.
- `routes/staff.py:262-274` `reset_any_staff_mfa` finds the user with `find_staff(..., roles=_RESETTABLE_ROLES)`, which excludes `licensee`.
- Tests: `tests/conftest.py:28-32` `TEST_SETTINGS` (one pool), `:69-78` patches `_get_jwks` with one JWKS, `:189-215` `auth_header(email, **claims)` mints a token for that pool.

### Cognito mock (`engineering/mocks/cognito/`)

On the SCRUM-243 branch, the mock is Floci (`floci/floci:2.6.0-compat`, pinned by digest), Compose service `cognito` on port 9229 with a persistent volume.
- `create_local_pool.py`, run by Floci once it is ready, creates pool `local_licensing` and client `licensing-local-client` (SRP, password, and refresh) with fixed IDs from pool tags, then every user in `users.json`: staff and demo PAs together. Each user not marked `invited` gets `Local-Passw0rd!` and an enrolled authenticator; the keys are written last to `/data/local-cognito/authenticator-keys.json`, which `totp.py --ready` (the health check) waits for.
- `users.json` holds 23 entries: six staff on `example.org`/`example.com`, three demo staff (`kansas.staff`, `kansas.admin`, `oklahoma.staff` at `demo.example`), and 14 demo PAs (`avery.active` to `ari.asked-again` at `demo.example`).
- `totp.py <email>` and `just totp <email>` print a user's current code; `totp.py --key <key>` prints the code for a setup key.
- Floci's email emulation keeps every message Cognito would send: `GET /_aws/ses` on port 9229 (4566 inside the container).
- Floci issues no `amr`, so `engineering/api/.env.example` sets `COGNITO_REQUIRE_AMR_MFA='false'`. It refuses `AdminDeleteSoftwareToken`, so an authenticator reset is tried only against a deployed pool.

### Client (`engineering/client/src/`)

- `lib/auth.ts`: one lazily built `CognitoUserPool` (`:13`); `signIn` (always SRP since SCRUM-243), `completeNewPassword`, `verifyTotpSetup`, `answerTotp`, `totpUri`, `isSessionExpired`, `signOut` (no revocation, `:158`), `getCurrentSession` (refreshes when the ID token has expired, `:163`). No sign-up or password-reset functions.
- `contexts/AuthContext.tsx`: `{isLoading, idToken, email}` and the sign-in steps; `contexts/CurrentUserContext.tsx` loads `GET /api/me`; `lib/navigation.ts:45-50` `portalFor(permissions)`.
- `lib/api.ts:9-22` calls `getCurrentSession()` before every request, which refreshes the token whenever it has expired, idle or not. Nothing handles `401`.
- `app/login/page.tsx`: one page with every step as local state (email and password, new password, TOTP enrolment with QR code, TOTP code); strings hard-coded; lazy `DevSignIns` (`:21-24`).
- `app/page.tsx`: three cards (`pa`, `staff`, `lookup`); `pa` and `staff` both link to `/login`.
- `components/AppShell.tsx`: one header; `goHomeAndSignOut` (`:58-76`). `components/ProtectedRoute.tsx`: signed-in check only. `components/ConfirmModal.tsx`: USWDS modal with `forceAction`.
- `lib/devSignIns.ts:9-32` lists one pool's users' emails with `ListUsers`; `scripts/check-deployed-build.sh` fails a build containing that call.
- No MSW: `src/tests/fetch.ts` stubs HTTP. Playwright is in `engineering/e2e/` with `signIn(page, user)` (answers the TOTP challenge with `authenticatorCode`, retrying in the next 30-second window), `authenticatorCodeForKey`, and `expectAccessible(page)` (`tests/fixtures.ts`).

## Desired End State

- From `/`, a PA chooses "Sign in or create an account", creates an account with an email and a password, confirms the address, enters the emailed code, sets up an authenticator app, and lands on an empty dashboard. Their `users` (`licensee`) and `practitioners` rows exist, and the welcome email is queued.
- Creating an account with an email that already has one shows exactly what a new email shows.
- "Forgot password?" from either sign-in page sends a code and lets the person set a new password, with the same reply whatever the email.
- A staff member's credentials fail at the PA entry and a PA's fail at the staff entry; a token from the wrong pool for the user's role gets `403`.
- After 9 minutes 30 seconds without input on any signed-in page, "Are you still there?" appears; "Stay signed in" keeps the session, any number of times; at 10 minutes the person is signed out to the sign-in page with "For your security, we signed you out. Sign in to continue." A request after 10 idle minutes gets `401`.
- With `pa_self_signup_enabled` set to `false`, Cognito refuses `SignUp` and the create-account page says creating an account is not open.
- `just user reset-mfa pa@example.com` makes a PA enrol a new authenticator at their next sign-in.

### Key Discoveries

- ADR-0009 point 3 already refuses a sign-in whose email is linked to another `sub` ("the same email in the other Cognito pool"), so one email in both pools is already safe.
- `prevent_user_existence_errors` is unset today, so `ForgotPassword` on the staff pool currently reveals whether a staff email exists.
- `getCurrentSession` refreshes on every API call; the document-scan poll (`lib/documents.ts:137`) would keep a session alive while idle. Refresh must be gated on activity, not on API calls.
- `signOut()` without a callback only clears local storage; the refresh token stays valid for 30 days.
- The welcome template (`welcome.txt`) does not use `first_name`, so a new PA with no name gets a correct email.

## What We're NOT Doing

- The PA profile and the uniform data set (SCRUM-107).
- "How joining works" (B1j) and anything of flow B after sign-in; the PA lands on the existing dashboard.
- Self-service lost-authenticator recovery (§5.1 deferral). LA1 shows the support contact placeholder from the wireframe.
- Staff profile (SP1) and PA profile (PR1–PR3b) pages, and the "Your profile" menu item.
- Making Floci refuse `SignUp` on an admin-create-only pool, or honour `PreventUserExistenceErrors`. Both are worked around (decisions 2 and 10), not fixed in Floci.
- Hiding from direct Cognito API calls whether an email is registered at sign-up (decision 1).
- A `prod` environment's tfvars.

## Implementation Approach

Infrastructure first, so the PA pool exists and its ids reach the API and client before anything reads them. Then the API learns to trust both pools and create a PA on first sign-in; until the client uses the PA pool, nothing changes for anyone. Then the client: PA sign-in and reset (PR 3), account creation (PR 4), and idle sign-out (PR 5), each usable on its own. End-to-end tests last, once the whole journey exists.

---

## Phase 1 (PR 1): the PA pool

### Overview

A second pool and web client, the self-signup flag, 10-minute tokens with revocation on both web clients, and the PA pool behind the same email sender, firewall, and alarms as the staff pool.

### Changes Required

#### 1. Variables and environments

**File**: `engineering/infrastructure/iac/components/app/opentofu/variables.tf`
- `pa_self_signup_enabled` (`bool`, no default): "Whether PAs may create their own accounts. Off, only an administrator can create one."

**Files**: `iac/environments/staging/us-east-1/app.tfvars` (`true`), `iac/environments/example/us-east-1/app.tfvars` (`false`, with a one-line comment as the other flags have).

#### 2. The PA pool and its web client

**File**: `engineering/infrastructure/iac/components/app/opentofu/cognito.tf`

`aws_cognito_user_pool.pa`, named `${var.environment_name}-licensing-pa`:
- `username_attributes` and `auto_verified_attributes` both `["email"]`.
- `admin_create_user_config.allow_admin_create_user_only` is the negation of `var.pa_self_signup_enabled`, with a comment: off, Cognito refuses `SignUp` and only an administrator can create an account.
- `verification_message_template`: confirm with a code; subject "Your PA Compact confirmation code"; message "Your PA Compact confirmation code is {####}. It works for 24 hours."
- `account_recovery_setting`: verified email only.
- `email_configuration`, `mfa_configuration = "ON"` with software tokens, and the password policy: the same as `main`. Factor the shared password policy and email configuration into `locals` so both pools read one definition.

`aws_cognito_user_pool_client.pa_web`:
- SRP and refresh only, no secret, `auth_session_validity = 15`.
- `prevent_user_existence_errors` set to `ENABLED`; `enable_token_revocation = true`.
- ID and access tokens valid for 10 minutes; refresh tokens for 12 hours (`token_validity_units`: minutes, minutes, hours). Twelve hours is how long an active session may last before the person signs in again: a working day.
- No OAuth settings: the PA client never uses the hosted UI.

`aws_cognito_user_pool_client.web` (staff): add the same existence-error prevention, token revocation, and token lifetimes. Check with `just plan app staging` that this updates the client in place.

`aws_iam_role_policy.ecs_task_cognito`: add a statement allowing `cognito-idp:AdminDeleteSoftwareToken` on the PA pool's ARN only.

#### 3. Email, firewall, alarms

- `ses.tf:45`: the condition's `aws:SourceArn` becomes the list of both pools' ARNs.
- `waf.tf`: `aws_wafv2_web_acl_association.cognito_pa` attaches the existing regional ACL to the PA pool. The rate limit counts per IP across both pools, which is what an attacker cycling between them would face. The alarm is unchanged (it watches the ACL's rule, not a pool).
- `alerting.tf`: a log metric filter `practitioners_registered` on the API log group, matching the `practitioner registered` message PR 2 logs.

#### 4. Settings out

- `secrets.tf`: add `pa_user_pool_id` and `pa_client_id` to the `cognito_config` JSON and raise `secret_string_wo_version` to 2.
- `ecs.tf`: `COGNITO_PA_USER_POOL_ID` and `COGNITO_PA_CLIENT_ID` from the secret for the API; `worker.tf`: `COGNITO_PA_USER_POOL_ID` for the Worker.
- `outputs.tf`: `cognito_pa_user_pool_id`, `cognito_pa_client_id`.
- `headers.tf`: no change (the CSP already allows the regional Cognito endpoint).
- `engineering/infrastructure/justfile`: `deploy` sets `NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID` and `NEXT_PUBLIC_COGNITO_PA_CLIENT_ID`; `cognito-env` prints them and `COGNITO_PA_*`.

The API and client ignore the new settings until PRs 2 and 3, so this PR changes nothing a user sees except shorter tokens (the client already refreshes an expired token before each request).

### Success Criteria

#### Automated Verification
- [x] `cd engineering/infrastructure && just check`
- [x] Checkov passes in CI (`.github/workflows/iac.yml`)

#### Manual Verification
- [ ] `just plan app staging` creates the PA pool, its client, the WAF association, and the IAM statement, updates the staff client and the secret in place, and replaces nothing
- [ ] After `just apply app staging`: staff sign-in on staging still works, and a staff session refreshes after 10 minutes of use
- [ ] `aws cognito-idp sign-up` against the staging PA client succeeds; with the flag set `false` in a scratch plan, the pool shows `AllowAdminCreateUserOnly: true`

---

## Phase 2 (PR 2): the API trusts both pools and creates a PA on first sign-in

### Overview

The API verifies a token against the pool that issued it, limits the role by pool, and creates the PA's records on their first request. PA authenticator resets reach the PA pool. The local mock gets a PA pool.

### Changes Required

#### 1. Settings

**File**: `engineering/api/licensing_api/config.py`
- `cognito_pa_user_pool_id: str`, `cognito_pa_client_id: str`.
- Replace the `cognito_issuer` and `cognito_jwks_url` properties with a small `CognitoPool(kind, pool_id, client_id)` list built from settings, each giving its issuer and JWKS URL.

**File**: `engineering/api/.env.example`: `COGNITO_PA_USER_POOL_ID='local_licensing_pa'`, `COGNITO_PA_CLIENT_ID='licensing-local-pa-client'`.

#### 2. Token verification

**File**: `engineering/api/licensing_api/auth.py`
- `UserPool` enum: `STAFF`, `PA`.
- `_verify_token` reads the unverified `iss` claim, picks the pool whose issuer it is (`401 INVALID_TOKEN` when none), then verifies the signature with that pool's JWKS, its client id as audience, and its issuer. `_get_jwks` is already cached per URL.
- `AuthClaims` gains `pool: UserPool`.
- `_check_sign_in` is unchanged and applies to both pools.

#### 3. The pool decides the role, and a PA's first request creates them

**File**: `engineering/api/licensing_api/context.py`

`get_current_user`:
1. Find the user by `sub`. If found, refuse with `403 USER_NOT_FOUND` when the role does not match the pool (`licensee` if and only if `UserPool.PA`).
2. Else find by email, as today, but link only a row whose role matches the pool.
3. Else, for a PA-pool token, call `register_practitioner(session, claims)` (below). For a staff-pool token, `403 USER_NOT_FOUND` as today.

Mismatch refusals use `USER_NOT_FOUND`, not a new code, so the response does not say the email has an account in the other pool.

**File**: `engineering/api/licensing_api/practitioners.py` (existing module of PA helpers)

`register_practitioner(session, claims) -> User`:
- `users.create_user(..., role=Role.LICENSEE, state_code=None, permissions={})` with `public_id=claims.sub`, created by the system context (the PA has no `users.id` until this row exists; ADR-0005's system user is the actor, as for Worker writes).
- `Practitioner(user_id=user.id)`, `write_history(..., before=None)`, `emit_event(..., EventType.PRACTITIONER_REGISTERED, practitioner)`, commit.
- Log `practitioner registered` with the practitioner id (no email).
- Two first requests in parallel: the second insert hits the unique `users.public_id` or `users.email` constraint. Catch that `IntegrityError`, roll back, and read the user by `sub` again.

Neither the email nor the name is copied onto `practitioners`: the sign-in email stays on `users.email`, and `correspondence_email` is the PA's to fill in SCRUM-107.

#### 4. PA authenticator reset

- `licensing_api/identity.py`: `create_identity_provider(settings, pool: UserPool)` picks the pool id; the module docstring says it covers PA accounts too.
- `licensing_api/accounts.py`: `account_handlers(staff_identity, pa_identity)`; `remove_authenticator` uses `pa_identity` for a `licensee`. `invite` is unchanged (PAs are never invited).
- `licensing_api/handlers.py`, `worker.py`: build both providers.
- `licensing_api/routes/staff.py`: `_RESETTABLE_ROLES` includes `Role.LICENSEE` for `/commission/users/reset-mfa` only; the route's description says it covers PAs. A PA in the response shows no state.
- `staff_cli/`: no change; `just user reset-mfa` already calls that route.

#### 5. ADR-0029: a user pool for PAs

`engineering/adrs/0029-a-user-pool-for-pas.md`: two pools; the pool decides the role; a PA's first request creates their records in `get_current_user`; the browser signs up directly and hides an existing account in the UI (decision 1); amends ADR-0009 point 3.

#### 6. The local mock

**Files**: `engineering/mocks/cognito/`
- `users.json`: the 14 demo PAs gain `"pool": "pa"`; every other entry stays in the staff pool. The keys file stays keyed by email, so `just totp` works for both pools.
- `create_local_pool.py`: creates a second pool, `local_licensing_pa`, set up as PR 1's `aws_cognito_user_pool.pa`: the shared password policy, `AllowAdminCreateUserOnly: False`, the verification message, MFA on, and tags fixing its ID and its client's. Its client, `licensing-local-pa-client`, has `PreventUserExistenceErrors`, token revocation, and the 10-minute token lifetimes of `pa_web`, and allows password sign-in so the script can enrol the demo PAs (a comment says so, as for the staff client). The pool and client constants and the pool-creating functions take the pool, so both are created by one code path. The "pool already exists" check looks for both, so an old volume with only the staff pool is rebuilt by `just infra`.
- The staff client gains the same token lifetimes and revocation, matching PR 1's `web`.
- `README.md`: the two pools, which users are in each, reading a sign-up or reset code from `curl -s localhost:9229/_aws/ses`, and two more differences: Floci answers an unknown email with an error where Cognito does not, and it accepts `SignUp` on a pool closed to it.
- `seed/demo.py`: unchanged. Seeds store no `sub`; a demo PA's row is linked by email on first sign-in, now through the PA pool.

#### 7. Tests

- `tests/conftest.py`: `TEST_SETTINGS` gains the PA pool; `_get_jwks` returns the test JWKS for either URL; `auth_header(email, pool=UserPool.STAFF, **claims)` sets `iss` and `aud` for the pool.
- `tests/test_auth.py`: a PA-pool token is accepted; a token whose issuer is neither pool is refused; a PA-pool issuer with the staff client's audience is refused.
- `tests/test_context.py` (through `GET /api/me`):
  - a PA-pool token with no user creates a `licensee` and a practitioner, and returns the user
  - it writes a `practitioners_history` row and one `practitioner.registered` event
  - a second request creates nothing more
  - a PA-pool token for a staff user's email returns `403 USER_NOT_FOUND`, and creates nothing
  - a staff-pool token for a PA's `sub` returns `403 USER_NOT_FOUND`
  - a staff-pool token with no user still returns `403 USER_NOT_FOUND`
  - a PA-pool token for an unlinked `licensee` row links it (the seeded case)
  - two parallel first requests create one user
- `tests/test_staff_routes.py`: `reset-mfa` for a PA writes `user.mfa_reset` and the event; a state admin cannot reset a PA.
- `tests/test_accounts.py`: the reset handler calls the PA provider for a `licensee` and the staff provider for staff.
- `tests/test_application_notifications.py`: already covers the welcome email with no name; no change.

#### 8. Docs

- `engineering/docs/roles-and-permissions.md`: the pool rule and first sign-in.
- `engineering/docs/staff-accounts.md`: resetting a PA's authenticator.
- `engineering/docs/architecture.md`: two pools in the container diagram.

### Success Criteria

#### Automated Verification
- [x] `cd engineering/api && just infra` starts Floci healthy with both pools; `just totp ari.asked-again@demo.example` prints a code
- [x] `cd engineering/api && just lint`
- [x] `cd engineering/api && just test-coverage` at 100%
- [x] `tests/test_event_catalogue.py` passes

#### Manual Verification
- [ ] With `just up`, a demo PA signs in through the existing login page after `.env` points the client at the PA pool, and their dashboard loads
- [ ] `aws cognito-idp sign-up --endpoint-url http://localhost:9229 --client-id licensing-local-pa-client ...`, then `confirm-sign-up` with the code from `curl -s localhost:9229/_aws/ses`, then enrolling an authenticator, returns an ID token with `email_verified: true`; `GET /api/me` with it creates the PA and the Worker queues the welcome email (visible in maildev)
- [ ] `just user reset-mfa` for a staging PA removes their authenticator (needs AWS credentials for staging)

---

## Phase 3 (PR 3): the client signs PAs and staff in on their own pools

### Overview

`auth.ts` gets a pool for each entry. PAs sign in at `/pa/login`, staff at `/login`. Both get "Forgot password?". The landing page's cards point at each entry. Login strings move to i18n.

### Changes Required

#### 1. Auth library

**File**: `engineering/client/src/lib/auth.ts`
- `type Entry = "pa" | "staff"`. `getUserPool(entry)` builds one `CognitoUserPool` per entry from `NEXT_PUBLIC_COGNITO_USER_POOL_ID` and `NEXT_PUBLIC_COGNITO_CLIENT_ID` (staff) and `NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID` and `NEXT_PUBLIC_COGNITO_PA_CLIENT_ID` (PA).
- `signIn(entry, email, password)`; the challenge callbacks are unchanged.
- `getCurrentSession()` looks for a signed-in user in either pool (the SDK keys its storage by client id, so at most one has a session after a sign-out of the other).
- `startPasswordReset(entry, email)` (`forgotPassword`) and `confirmPasswordReset(entry, email, code, newPassword)` (`confirmPassword`). Both answer an unknown email as they answer a known one: `startPasswordReset` resolves on `UserNotFoundException`, and `confirmPasswordReset` reports it as a code not accepted (decision 2).
- `signOut()` passes a callback, so the SDK revokes the refresh token; it resolves once revocation finishes or fails (a failed revocation still clears the local session).

**File**: `engineering/client/.env.example`: `NEXT_PUBLIC_COGNITO_PA_USER_POOL_ID=local_licensing_pa`, `NEXT_PUBLIC_COGNITO_PA_CLIENT_ID=licensing-local-pa-client`.

#### 2. Pages

The login page's steps (new password, TOTP enrolment, TOTP code) become a `SignInSteps` component shared by both entries, so the QR code and code entry are written once.

- `src/app/login/page.tsx`: staff entry (A3, A4, A5, A6); heading "Sign in", "Forgot password?" links to `/forgot-password?entry=staff`.
- `src/app/pa/login/page.tsx`: PA entry (A3p, A6p, C7b for a PA whose authenticator was reset); "Forgot password?" links to `/forgot-password?entry=pa`. PR 4 adds "Don't have an account? Create an account".
- `src/app/forgot-password/page.tsx`: FP1 (email), then FP2 (code and new password, "The code works for one hour."), then the entry's sign-in page with the "Password changed" success alert (A3r). The neutral reply: "If {email} has an account, we've sent a code to it."
- `src/app/cant-get-a-code/page.tsx`: LA1, with the wireframe's `{contact}` placeholder kept until the Commission answers.
- `src/app/page.tsx`: the `pa` card links to `/pa/login` (PR 4 changes it to create-account); `staff` to `/login`.
- Both sign-in pages show `DevSignIns` for their own pool: `listMockUsers(poolId)`.

#### 3. Strings

`src/i18n/en/auth.json` (registered in `i18n/config.ts` and `@types/resources.ts`): every sign-in, reset, and help string, using the wireframes' words ("Set up your sign-in code", "Enter your code", "6-digit code"). Each error sits next to its field, worded as the wireframe note asks; CompactConnect's wording for a wrong email or password is the starting point.

#### 4. Tests and stories

- `lib/auth.test.ts`: each entry uses its own pool; reset functions; `signOut` revokes and still clears on a failed revocation.
- `app/pa/login/page.test.tsx`, `app/forgot-password/page.test.tsx`, `app/cant-get-a-code/page.test.tsx`, updated `app/login/page.test.tsx`: each step, errors, and axe.
- Stories for `SignInSteps` and each page's form.

### Success Criteria

#### Automated Verification
- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit && pnpm test:coverage` (100%)
- [x] `pnpm build` and `scripts/check-deployed-build.sh` (built with an empty `NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD`)
- [x] Existing Playwright spec passes with demo PAs signing in at `/pa/login` (`engineering/e2e/tests/fixtures.ts`: `signIn` and `attemptSignIn` take the entry; the TOTP answer and retry are unchanged)

#### Manual Verification
- [ ] Locally: a demo PA signs in at `/pa/login`; the same PA's credentials fail at `/login`; a staff user's fail at `/pa/login`
- [ ] Locally: forgot password with the code from `/_aws/ses` sets a new one, and an unknown email shows the same reply
- [ ] Staging with `just up staging`: a PA with an authenticator signs in with a code and the API accepts the `amr` claim (needs AWS credentials)

---

## Phase 4 (PR 4): a PA creates an account

### Overview

AC1 → AC2 → AC3 → C7b → dashboard, with the neutral reply for an email that already has an account.

### Changes Required

#### 1. Auth library

**File**: `engineering/client/src/lib/auth.ts`
- `signUp(email, password)` resolves to `"codeSent"` or `"closed"`.
  - `UsernameExistsException`: call `resendConfirmationCode`, ignore its outcome, and resolve `"codeSent"`.
  - A sign-up refused because the pool is admin-create only (`NotAuthorizedException`): resolve `"closed"`.
  - A password the policy refuses (`InvalidPasswordException`) is raised for the form to show.
- `confirmSignUp(email, code)` and `resendSignUpCode(email)` on the PA pool.

#### 2. Pages

`src/app/pa/create-account/page.tsx`, one page with the steps as state, as the login page does, so the password stays in memory only between steps:
1. **AC1 Create an account**: what the account is for, email, password (the policy as the hint), "Already have an account? Sign in".
2. **AC2 Is this email address right?**: the address, "Change" (back to AC1), "Create account" (calls `signUp`).
3. **AC3 Confirm your email address**: the code; "Send a new code". A wrong or expired code shows its error by the field. The page never says whether the address already had an account.
4. After `confirmSignUp`, sign in with the email and password still in memory, then **C7b** (the shared enrolment step). Floci asks for enrolment as Cognito does.
5. `/dashboard`. The first `GET /api/me` creates the PA (PR 2).

An existing, confirmed email reaches AC3 and no code arrives; AC3's copy says "If you already have an account, sign in instead." with a link to `/pa/login`.

With the flag off, step 2 shows "Creating an account is not open yet." and no form.

`src/app/page.tsx`: the `pa` card links to `/pa/create-account`. `src/app/pa/login/page.tsx` gains the "Create an account" link.

#### 3. Tests and stories

- `lib/auth.test.ts`: `signUp` for a new email, an existing email (resends, same result), a closed pool, and a refused password; a failed resend still resolves `"codeSent"`.
- `app/pa/create-account/page.test.tsx`: each step; the existing-email path shows the same text as a new email (compared whole, both cases); wrong code; closed; axe.
- Stories for each step.

### Success Criteria

#### Automated Verification
- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit && pnpm test:coverage` (100%)
- [x] `pnpm build` and `scripts/check-deployed-build.sh`

#### Manual Verification
- [ ] Locally: create an account with a new email and the code from `/_aws/ses`, enrol with an authenticator app (or `totp.py --key` with the setup key); the dashboard loads; maildev has the welcome email
- [ ] Locally: creating an account with a demo PA's email shows the same pages
- [ ] Locally: "Send a new code" puts a second code in `/_aws/ses`, and the first is refused
- [ ] Staging: create an account, receive the code by email, enrol an authenticator with a phone, and reach the dashboard
- [ ] Staging, in a scratch plan with `pa_self_signup_enabled = false`: the create-account page says creating an account is not open (Floci cannot show this)

---

## Phase 5 (PR 5): idle sign-out

### Overview

Everyone signed in is signed out after 10 minutes without input, with a 30-second warning, and the session is refreshed only while they are active.

### Changes Required

#### 1. Activity

**File**: `engineering/client/src/contexts/IdleContext.tsx` (new), inside `AuthProvider` in `app/layout.tsx`
- While someone is signed in, listens for `pointerdown`, `keydown`, `scroll`, and `visibilitychange` (passive listeners, throttled to once a second) and records the last activity time.
- At 9:30 idle, opens the warning; at 10:00, calls `signOut()` (which revokes) and goes to the entry's sign-in page with `?signedOut=idle`.
- "Stay signed in" counts as activity and closes the warning. Nothing limits how many times (WCAG 2.2.1 asks for at least ten).
- Times are measured against the clock, not counted in a timer, so a laptop that sleeps past 10 minutes is signed out when it wakes.
- Activity in one tab counts for the others through a `storage` event on a last-activity key.

#### 2. Refresh only while active

**File**: `engineering/client/src/lib/api.ts`
- `bearerToken()` asks the idle context whether the person is idle; if so, it does not refresh and the request fails as "Not authenticated". A background poll therefore cannot keep a session alive.

#### 3. The warning and the sign-in alert

- `components/IdleWarning.tsx`: `ConfirmModal` with "Are you still there?", the time left, and one button, "Stay signed in" (IS1). The time left is announced politely, not every second.
- Both sign-in pages show the info alert "For your security, we signed you out. Sign in to continue." when `signedOut=idle`.
- Strings in `auth.json`.

#### 4. ADR-0030: idle sign-out by token lifetime

`engineering/adrs/0030-idle-sign-out-by-token-lifetime.md`: the 10-minute tokens, refresh only while active, revocation at sign-out; why not a server-side activity record (a write on every request, and a migration, for the same guarantee); the residual risk (a copied refresh token works until revoked or 12 hours old).

#### 5. Tests, stories, docs

- `contexts/IdleContext.test.tsx` with fake timers: no warning at 9:29; warning at 9:30; "Stay signed in" resets; sign-out at 10:00 goes to the right entry; another tab's activity resets; ten extensions in a row all work.
- `lib/api.test.ts`: an idle session is not refreshed.
- Story for `IdleWarning`.
- `engineering/docs/security/infrastructure.md`: the sign-in section gains token lifetimes and idle sign-out.

### Success Criteria

#### Automated Verification
- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit && pnpm test:coverage` (100%)

#### Manual Verification
- [ ] Locally, then on staging: leave a signed-in page for 10 minutes; the warning appears at 9:30, sign-out at 10:00; a request replayed with the last ID token gets `401`
- [ ] Locally (`--endpoint-url http://localhost:9229`) and on staging: after an idle sign-out, the refresh token is refused (`aws cognito-idp initiate-auth --auth-flow REFRESH_TOKEN_AUTH`)
- [ ] The warning is read by VoiceOver, and "Stay signed in" is reachable by keyboard

---

## Phase 6 (PR 6): end-to-end tests

### Overview

Playwright covers the PA journey, the separation of entries, and idle sign-out, with an accessibility scan on every page visited.

### Changes Required

**Files**: `engineering/e2e/tests/`
- `fixtures.ts`: `signIn(page, user, entry)`; `newPaEmail()` giving a unique address per run; `latestEmailedCode(email)` reading the newest code sent to an address from Floci's `GET /_aws/ses`.
- `pa-account.spec.ts`:
  - "A PA creates an account, confirms their email, sets up an authenticator app, and sees an empty dashboard" (create account, check the address, a wrong code, then the emailed code, then enrolment with `authenticatorCodeForKey` on the setup key, then the dashboard with no application)
  - "Creating an account with an email that already has one looks the same as a new one"
  - "A PA who forgot their password sets a new one and signs in"
  - "Asking to reset the password of an email with no account looks the same as for one with an account"
- `sign-in-entries.spec.ts`:
  - "Staff cannot sign in at the PA entry"
  - "A PA cannot sign in at the staff entry"
- `idle-sign-out.spec.ts` (Playwright's `page.clock`):
  - "After nine and a half idle minutes, the PA is asked if they are still there"
  - "Choosing to stay signed in keeps the PA on their page"
  - "After ten idle minutes, the PA is signed out and told why"
- `expectAccessible(page)` on each page visited.
- `.github/workflows/e2e.yml`: the client build gets the PA pool settings.

### Success Criteria

#### Automated Verification
- [ ] `cd engineering/e2e && pnpm test` against `just up`
- [ ] E2E workflow passes in CI

#### Manual Verification
- [ ] The product manager reads the test titles and accepts them as the story's coverage

---

## Testing Strategy

### API tests (through the endpoints, against Postgres)
- Each pool's tokens accepted; foreign issuers and mismatched audiences refused.
- The pool → role rule from both sides, for linked and unlinked users.
- First sign-in: records, history, event, idempotence, and a race.
- PA authenticator reset through the Commission route; refused for a state admin.

### E2E tests (Playwright)
- Golden path: create account, confirm, enrol an authenticator, dashboard. Error paths: wrong code, wrong entry, idle sign-out.
- Not covered locally: the `amr` claim (Floci issues none) and a pool closed to sign-up (Floci accepts `SignUp`); both are checked on staging.

### Manual testing steps
1. On staging (flag on), create an account with a real mailbox; confirm the code arrives from the SES sender; enrol an authenticator; reach the dashboard.
2. Create an account again with the same email; the pages are the same, and the inbox gets a fresh code only if the first account was never confirmed.
3. Reset a password for an email with no account; the reply is the same and no email arrives.
4. Run `just user reset-mfa` for that PA; their next sign-in asks for a new authenticator.
5. Leave the dashboard idle; check the warning, the sign-out, and that the last ID token is refused.

## Security Impact Assessment

- **Data**: a PA's email and password (the password only ever between the browser and Cognito); their TOTP secret (browser and Cognito only, drawn as a QR code locally, ADR-0024); a new `users` row with the email and an empty `practitioners` row. Tier: PII. No disciplinary data.
- **Flow**: browser → Cognito (sign-up, confirm, sign-in, TOTP, reset, revoke) through the regional firewall; browser → CloudFront → API with the ID token; API → Postgres in one transaction; Worker → SES for the welcome email; Worker → Cognito for a reset.
- **Protection**: TLS throughout; TOTP required by the pool and checked by the API (`amr`); the pool → role rule stops a PA-pool token from acting as staff even with a matching email; neutral replies at sign-up (UI), reset, and confirm (Cognito); 10-minute tokens and revocation; the firewall's sign-in rate limit and alarm cover both pools; self-signup off unless an environment opts in. The new log line carries the practitioner id, not the email.
- **What could go wrong**:
  - Account enumeration through a direct `SignUp` call to Cognito. Accepted (decision 1); the rate limit slows it.
  - Fake-account creation. Each account needs a reachable mailbox and an authenticator; a practitioner row holds nothing until the PA fills it in, and nothing is shared with a state until they apply. The rate limit and the registration metric make a surge visible.
  - A staff email registered in the PA pool. It becomes a separate `licensee` user only if no `users` row has that email; otherwise the sign-in is refused (`users.email` is unique, and the mismatch is `403`).
  - A copied refresh token outlives the idle sign-out if revocation failed. Bounded at 12 hours (ADR-0030).
  - Floci differing from Cognito where it matters for enumeration. It reveals unknown emails where Cognito does not; the client's handling of `UserNotFoundException` hides that in the UI either way, and the staging checks confirm Cognito's behaviour.

## Dates and Deadlines

Not applicable: no calendar dates or day counts. The 10-minute idle limit and token lifetimes are durations, enforced by Cognito and the browser clock.

## Migration Notes

Not applicable: no schema change. `users.role` and `chk_users_state_code` already allow a `licensee` with no state.

## Documentation Updates

- ADR-0029 (PR 2), ADR-0030 (PR 5).
- `engineering/docs/security/infrastructure.md`: two pools, token lifetimes, idle sign-out, the firewall on both pools (PRs 1, 5).
- `engineering/docs/roles-and-permissions.md`, `staff-accounts.md`, `architecture.md` (PR 2).
- `engineering/mocks/cognito/README.md` (PR 2).
- `product/context/flows/07-domain-event-catalogue.md`: no change (the row already names U-01 as producer).
- Docstrings and JSDoc on every new function and component.
- No new dependency, so nothing for the Commission's consent.

## Performance Considerations

- Active users refresh their token every 10 minutes instead of every 60: one extra Cognito call per user per 10 minutes, well inside Cognito's quotas at pilot scale.
- First sign-in adds one transaction, once per PA. Every other request is unchanged: one `users` read.
- The idle listeners are passive and throttled to once a second.

## References

- Jira: SCRUM-106; wireframes from SCRUM-102 (handoff comment on SCRUM-106)
- Plans: `engineering/thoughts/shared/plans/api/2026-11-17-SCRUM-104-authorization-and-mfa.md`, `engineering/thoughts/shared/plans/cross-cutting/2026-12-08-SCRUM-105-staff-provisioning.md`, `engineering/thoughts/shared/plans/cross-cutting/2026-12-14-SCRUM-243-floci-local-cognito.md`
- Similar implementation: first-sign-in linking `engineering/api/licensing_api/context.py:39-66`; Worker Cognito calls `engineering/api/licensing_api/identity.py`; sign-in steps `engineering/client/src/app/login/page.tsx`
