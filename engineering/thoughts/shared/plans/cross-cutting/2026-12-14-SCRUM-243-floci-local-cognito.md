# Floci as the Local Cognito Implementation Plan

## Overview

Replace cognito-local with [Floci](https://github.com/floci-io/floci) as the
local Cognito, so the browser signs in locally and in CI with SRP and TOTP, as
it does against a deployed pool. Every seeded user except
`backfill@example.com` is enrolled in TOTP when Floci starts; developers read a
code with `just totp <email>`, and the end-to-end tests answer real TOTP
challenges. The browser's auth-flow setting is removed, and
`COGNITO_REQUIRE_MFA` is renamed `COGNITO_REQUIRE_AMR_MFA`. ADR-0028 records the
change, supersedes ADR-0010, and amends ADR-0025.

## Related

- **Spec**: Jira SCRUM-243 is the spec. It is developer tooling with no product
  story. The local-stack line of `product/backlog/mvp-jira-tickets.md:74`
  names cognito-local and is updated to Floci.
- **Flows**: none changed. Sign-in sits under every flow; no flow's behaviour
  changes.
- **Compact rules**: none encoded.
- **Decisions**: D4 (TOTP required for all users), `mvp-ticket-breakdown.md:118`.
- Jira: SCRUM-243; found while investigating SCRUM-196.
- ADRs: [ADR-0010](../../../../adrs/0010-local-sign-in-uses-password-auth.md)
  (superseded), [ADR-0025](../../../../adrs/0025-local-totp-against-the-staging-pool.md)
  (amended), [ADR-0026](../../../../adrs/0026-totp-required-at-every-sign-in.md)
  (its setting renamed), [ADR-0020](../../../../adrs/0020-development-only-sign-in-list.md)
  (the list reads the email attribute),
  [ADR-0027](../../../../adrs/0027-pycognito-for-command-line-sign-in.md)
  (the staff command-line tool's SRP sign-in, on `main`).
- **Area**: cross-cutting (mocks, api, staff command-line tool, client, e2e,
  infrastructure justfile, docs)

## Constitution Check

- **I. Idiomatic Python and FastAPI.** The API changes only a setting's name.
  The startup hook is local tooling under `engineering/mocks/`, written with
  boto3, which the API already uses.
- **III. Test coverage.** `auth.py`, `config.py`, `auth.ts`, and
  `devSignIns.ts` keep 100% line and branch coverage. The two auth-flow tests
  are replaced by one, because the setting they covered no longer exists.
- **IV. No mock code in production.** This plan removes an exception: the
  browser's `NEXT_PUBLIC_COGNITO_AUTH_FLOW` (ADR-0010) goes, so the browser runs
  the same SRP code locally and deployed. Floci runs outside the process and is
  reached through the endpoint URL alone. Two exceptions remain, each recorded:
  `COGNITO_REQUIRE_AMR_MFA` (ADR-0026, because Floci issues no `amr`) and the
  development sign-in list (ADR-0020). The local app client also allows
  password sign-in for the staff tool (ADR-0028); that is configuration of the
  stand-in, not a code path.
- **V. E2E.** The sign-in tests answer TOTP challenges, and a new test covers
  the invited-staff path: new password, enrolment, dashboard.
- **VI, XIII, XIV.** Not touched: no writes, dates, or migrations.
- **VII. Zero trust.** Floci's users, password, and TOTP keys are local values
  in a Docker volume, never in git. The deployed app client is unchanged: SRP
  and refresh only.
- **VIII. Observability.** Not affected: sign-in is between the browser and
  Cognito.
- **IX.** This plan links SCRUM-243 and D4; ADR-0028 links this plan.
- **XI. Prose.** ADR-0028; the mock's README; root README; `architecture.md`;
  `demo.md`; `security/infrastructure.md`; `staff-accounts.md`; the E2E
  README. Floci is new
  third-party software (MIT), named in the PR for the Commission's consent
  (SOW §7.5); it is local tooling and ships in no deliverable image.
- **XII. A fresh clone runs from the README.** `just infra` and `just up` start
  Floci with no AWS account; `.env.example` files keep working values; the
  README's commands are run in review.
- **XV. Reviewable.** About 300 hand-written production lines: the startup
  hook (~130), `totp.py` (~40), Dockerfile and Compose (~30), justfiles (~10),
  client and API (~20 net). Under the limit.

## Current State Analysis

- `engineering/mocks/cognito/Dockerfile:2` builds cognito-local, pinned by
  digest, with `db/local_licensing.json` (23 users, fixed `sub`s, one pool
  `local_licensing`) and `db/clients.json` (`licensing-local-client`, password
  and refresh only). Its entrypoint writes the issuer from `ISSUER_DOMAIN`
  (`Dockerfile:4-7`).
- Compose service `cognito-local` on `${COGNITO_PORT:-9229}:9229`
  (`engineering/api/docker-compose.yaml:89-95`); no volume.
- The client signs in with `NEXT_PUBLIC_COGNITO_AUTH_FLOW || "USER_SRP_AUTH"`
  (`engineering/client/src/lib/auth.ts:85-87`); the local `.env.example` sets
  `USER_PASSWORD_AUTH` (`engineering/client/.env.example:24`). `just deploy` and
  `just cognito-env` set it empty (`engineering/infrastructure/justfile:45,65`).
- `listMockUsers` returns each user's `Username` (`devSignIns.ts:25`).
- The API refuses a token without `mfa` in `amr` unless
  `cognito_require_mfa` is off (`auth.py:88`, `config.py:35`); only
  `engineering/api/.env.example:45` turns it off, and no deployed environment
  sets it, so the rename needs no infrastructure change.
- The E2E `signIn` helper fills email and password and expects to leave
  `/login` (`engineering/e2e/tests/fixtures.ts:69-75`). Tests run
  `fullyParallel` with the default 30-second timeout; `sign-in.spec.ts` signs in
  as `ADMIN_USER` in several tests.
- The sign-in page shows the setup key in `data-testid="totp-secret"`
  (`engineering/client/src/app/login/page.tsx:265`) and "Code not accepted"
  for a refused code (`i18n/en/login.json:8`).
- Seeds store no `sub`; a user row is linked to a Cognito account by email on
  first sign-in (`licensing_api/context.py:46`).
- The staff command-line tool signs in with `COGNITO_AUTH_FLOW`
  (`engineering/api/staff_cli/settings.py:16-20`); the local `.env.example`
  sets `USER_PASSWORD_AUTH` (`engineering/api/.env.example:46-49`). Both
  comments give the mock's lack of SRP as the reason.
- The Worker invites staff with `AdminCreateUser` and removes an authenticator
  with `AdminDeleteSoftwareToken` (`licensing_api/identity.py:38-72`).
  `engineering/docs/staff-accounts.md:21-25` reads an invitation's temporary
  password from `docker logs pa-compact-cognito-local-1`.

## Desired End State

- `just infra`, `just up`, and the E2E workflow run Floci in place of
  cognito-local, on the same host port, with the same pool and client IDs, and
  no AWS account.
- The browser signs in with `USER_SRP_AUTH` everywhere; no setting chooses a
  flow.
- Every seeded user but `backfill@example.com` is asked for a TOTP code;
  `just totp <email>` prints it. `backfill@example.com` sets a new password and
  enrols an authenticator.
- The E2E suite passes against Floci, including the enrolment test.
- `COGNITO_REQUIRE_AMR_MFA` replaces `COGNITO_REQUIRE_MFA`.
- ADR-0028 is in `engineering/adrs/`; ADR-0010 and ADR-0025 point to it.

### Key Discoveries

Checked against `floci/floci:2.6.0-compat` on 2026-12-11:

- The `floci:override-id` pool tag fixes the pool ID (`local_licensing`), and
  `floci:override-cognito-client-id=use-name` makes the client ID the client
  name (`licensing-local-client`).
- The issuer is `{FLOCI_BASE_URL}/{poolId}`, and JWKS is at
  `/{poolId}/.well-known/jwks.json`, so `FLOCI_BASE_URL=http://localhost:9229`
  keeps the API's issuer and JWKS settings as they are.
- Unsigned `ListUsers` works and answers CORS for an origin in
  `FLOCI_SECURITY_EXTRA_CORS_ALLOWED_ORIGINS`. With `UsernameAttributes=email`,
  `Username` is the user's UUID; the email is an attribute.
- `MfaConfiguration` and `SoftwareTokenMfaConfiguration` are set with
  `SetUserPoolMfaConfig`, not `CreateUserPool`.
- With `FLOCI_STORAGE_MODE=persistent` on a volume, users survive a restart.
- `sub` cannot be set; it is a fresh UUID per user. Seeds do not depend on it.
- Enrolment by script works with password sign-in: `InitiateAuth` returns
  `MFA_SETUP`, then `AssociateSoftwareToken`, `VerifySoftwareToken`, and
  `RespondToAuthChallenge` return tokens, and the next sign-in returns
  `SOFTWARE_TOKEN_MFA` (checked 2026-12-14).
- `AdminCreateUser` with `DesiredDeliveryMediums=['EMAIL']`, and its
  `RESEND`, send the invitation through Floci's own email emulation, not SMTP.
  `GET /_aws/ses` lists the emails; the body is Floci's wording, "Your username
  is <sub> and temporary password is <password>", not the template in
  `cognito.tf`.
- `AdminDeleteSoftwareToken` answers `UnsupportedOperation`, as cognito-local
  refused it, so removing an authenticator cannot be tried locally.
- From the SCRUM-243 spike: SRP, `NEW_PASSWORD_REQUIRED`, `MFA_SETUP`,
  `SOFTWARE_TOKEN_MFA`, code reuse, and wrong-password errors behave as Cognito
  does; ID tokens have no `amr`; Floci needs `Session` on the SRP
  `PASSWORD_VERIFIER` answer, which pycognito omits.

## What We're NOT Doing

- Dropping `COGNITO_REQUIRE_AMR_MFA`: Floci issues no `amr`.
- Changing the staff command-line tool's code. It keeps
  `COGNITO_AUTH_FLOW='USER_PASSWORD_AUTH'` locally; only its comments change.
- Making authenticator removal work locally: Floci does not support
  `AdminDeleteSoftwareToken`. A follow-up ticket asks Floci for it.
- Matching the invitation email's wording locally: Floci uses its own.
- The PA pool and self sign-up (SCRUM-106); its plan (PR #312) is revised for
  Floci after this merges.
- Removing `just up <env>` and `just cognito-env`: they still check a change
  against real Cognito, including `amr`.
- Renaming `backfill@example.com`.
- Changing the deployed pool or client in `cognito.tf`.

## Implementation Approach

Floci replaces cognito-local inside `engineering/mocks/cognito/`, so the
directory, the Dependabot entry, the Compose build context, and the host port
stay. A Python startup hook, run by Floci when it is ready, creates the pool,
client, and users, and enrols users with the same calls the browser makes. The
users' authenticator keys stay in Floci's volume; one script, `totp.py`,
computes codes for the hook, `just totp`, and the E2E tests, so there is one
TOTP implementation.

## Phase 1: Floci as the Local Cognito

### Overview

Floci starts under `just infra`, `just up`, and CI, with the pool, client, and
enrolled users.

### Changes Required

#### 1. Image

**File**: `engineering/mocks/cognito/Dockerfile`
**Changes**: replace cognito-local. Pin the digest that
`docker buildx imagetools inspect floci/floci:2.6.0-compat` prints.

```dockerfile
# Local tooling only: never built for or deployed to AWS.
# The -compat image has Python and boto3, which the startup hook uses.
FROM floci/floci:2.6.0-compat@sha256:<digest>
COPY totp.py users.json /opt/local-cognito/
COPY create_local_pool.py /etc/floci/init/ready.d/10-create-local-pool.py
ENV PYTHONPATH=/opt/local-cognito
HEALTHCHECK --interval=2s --timeout=2s --retries=60 CMD python3 /opt/local-cognito/totp.py --ready || exit 1
```

Delete `db/` and the untracked `node_modules/`.

#### 2. The local users

**File**: `engineering/mocks/cognito/users.json` (new)
**Changes**: the 23 emails from `db/local_licensing.json`, in the same order,
as a list. `backfill@example.com` is an object marking that it gets a
temporary password and no authenticator; the others are plain strings. The
passwords are written in the hook, next to a comment that says they are
local-only values.

#### 3. TOTP codes

**File**: `engineering/mocks/cognito/totp.py` (new)
**Changes**: standard library only (`base64`, `hmac`, `hashlib`, `struct`,
`time`, `json`, `urllib`, `pathlib`).

- `code_for_key(key: str, at: float | None = None) -> str`: RFC 6238, SHA-1,
  30 seconds, 6 digits.
- `KEYS_FILE = Path('/data/local-cognito/authenticator-keys.json')`, in Floci's
  volume, so it is deleted with the users it belongs to.
- Command line: `totp.py <email>` prints that user's current code;
  `totp.py --key <key>` prints the code for a key (the E2E enrolment test);
  `totp.py --ready` exits 0 once the hook has written the keys file and
  `/_floci/init` reports the `ready` phase complete. An unknown email exits
  non-zero with "No authenticator for <email>. Run `just infra` to recreate the
  local users."

#### 4. Startup hook

**File**: `engineering/mocks/cognito/create_local_pool.py` (new)
**Changes**: boto3 against `http://localhost:4566`, with the image's preset
local credentials.

1. If `DescribeUserPool(local_licensing)` succeeds, exit 0: the volume already
   holds the users, and the keys file with them.
2. `CreateUserPool`: name `local_licensing`, `UsernameAttributes=['email']`,
   `AutoVerifiedAttributes=['email']`,
   `AdminCreateUserConfig={'AllowAdminCreateUserOnly': True}`, the password
   policy from `cognito.tf`, tags `floci:override-id=local_licensing` and
   `floci:override-cognito-client-id=use-name`.
3. `SetUserPoolMfaConfig`: `MfaConfiguration='ON'`, software tokens enabled.
4. `CreateUserPoolClient`: name `licensing-local-client`, no client secret,
   `ExplicitAuthFlows=['ALLOW_USER_SRP_AUTH', 'ALLOW_USER_PASSWORD_AUTH',
   'ALLOW_REFRESH_TOKEN_AUTH']`, `AuthSessionValidity=15`. A comment says why
   password sign-in is allowed: the staff command-line tool's SRP library does
   not send what Floci requires, and the browser has no setting that picks it.
5. For each user: `AdminCreateUser` with `email` and `email_verified=true`,
   `MessageAction='SUPPRESS'`, and the temporary password. For every user but
   `backfill@example.com`, `AdminSetUserPassword(Permanent=True)` with the
   shared password, then enrol: `InitiateAuth(USER_PASSWORD_AUTH)` returns
   `MFA_SETUP`; `AssociateSoftwareToken(Session)` returns the key;
   `VerifySoftwareToken(Session, UserCode=code_for_key(key))`;
   `RespondToAuthChallenge(MFA_SETUP, Session)`.
6. Write `{email: key}` to `KEYS_FILE` through a temporary file and a rename,
   last, so `--ready` passes only when every user is enrolled.

A failure exits non-zero, which stops Floci, so `docker compose up --wait`
fails with the hook's error in the container log.

#### 5. Compose

**File**: `engineering/api/docker-compose.yaml`
**Changes**: rename the service `cognito`, and run Floci.

```yaml
  # Sign-in: Floci with the local pool and users (engineering/mocks/cognito)
  cognito:
    build: ../mocks/cognito
    ports:
      - "${COGNITO_PORT:-9229}:4566"
    environment:
      # Tokens name this address as their issuer; the API refuses a token unless it
      # matches the address where the API reaches Floci.
      FLOCI_BASE_URL: http://${COGNITO_HOST:-localhost}:${COGNITO_PORT:-9229}
      FLOCI_SECURITY_EXTRA_CORS_ALLOWED_ORIGINS: ${CLIENT_BASE_URL:-http://localhost:3000}
      FLOCI_STORAGE_MODE: persistent
      FLOCI_STORAGE_PERSISTENT_PATH: /data
      FLOCI_INIT_HOOKS_TIMEOUT_SECONDS: "120"
    volumes:
      - cognito-data:/data
```

Add `cognito-data:` under the top-level `volumes:`. `just infra-down` already
runs `down -v`, which deletes it; `just up` and `just services` keep it, so a
restart keeps each user's `sub`, which the database has linked.

#### 6. Reading a code

**Files**: `engineering/api/justfile`, root `justfile`
**Changes**:

```just
# Print the authenticator code for a local user, such as `just totp alex.admin@example.org`
totp email:
    docker compose -p pa-compact exec -T cognito python3 /opt/local-cognito/totp.py {{ email }}
```

The root recipe calls `cd engineering/api && just totp {{ email }}`, as `seed`
does.

#### 7. Dependabot

`.github/dependabot.yml:93`: the comment reads "Floci image". The
`CKV_DOCKER_3` row in `engineering/docs/security/false-positives.md:37` stays
true; check Checkov's report for new findings on the Dockerfile.

### Success Criteria

#### Automated Verification

- [ ] `cd engineering/api && just infra` starts every service healthy.
- [ ] `curl -s localhost:9229/local_licensing/.well-known/openid-configuration`
      shows `"issuer":"http://localhost:9229/local_licensing"`.
- [ ] `cd engineering/api && just totp alex.admin@example.org` prints six digits;
      `just totp backfill@example.com` exits non-zero.
- [ ] `docker compose -p pa-compact restart cognito`, then the same `just totp`
      prints a code: the hook skipped, and the keys survived.
- [ ] `pre-commit run --files <changed files>` passes.

#### Manual Verification

- [ ] `docker compose -p pa-compact logs cognito` shows the hook finishing with
      no error.

**Implementation Note**: pause after this phase for manual confirmation.

---

## Phase 2: Client and API Settings

### Overview

The browser always uses SRP, the sign-in list shows emails, and the API's
setting gets its new name.

### Changes Required

#### 1. Sign-in

**File**: `engineering/client/src/lib/auth.ts`
**Changes**: `user.setAuthenticationFlowType("USER_SRP_AUTH")`; the JSDoc drops
the sentence about another flow and ADR-0010. The comment at `:18` reads
"Local development sets it to the local Cognito's address."

**File**: `engineering/client/src/lib/auth.test.ts`
**Changes**: replace the two flow tests (`:76-104`) with one, "signs in with
the USER_SRP_AUTH flow".

#### 2. The sign-in list

**File**: `engineering/client/src/lib/devSignIns.ts`
**Changes**: return each user's `email` attribute. The JSDoc says why: the
local Cognito's `Username` is the user's ID, as Cognito's is for a pool that
signs in by email.

```ts
const { Users } = (await response.json()) as {
  Users: { Attributes: { Name: string; Value: string }[] }[];
};
return Users.flatMap((user) =>
  user.Attributes.filter((attribute) => attribute.Name === "email").map(
    (attribute) => attribute.Value,
  ),
).sort();
```

**File**: `engineering/client/src/lib/devSignIns.test.ts`
**Changes**: responses carry `Attributes`; a user without `email` is left out.

#### 3. Client settings

- `engineering/client/.env.example:15-24`: drop `NEXT_PUBLIC_COGNITO_AUTH_FLOW`;
  the comment says Floci locally, Cognito in AWS, SRP in both.
- `engineering/infrastructure/justfile:45,65`: drop
  `NEXT_PUBLIC_COGNITO_AUTH_FLOW`; the `cognito-env` comment drops "and auth
  flow".

#### 4. The API's setting

- `engineering/api/licensing_api/config.py:33-35`:
  `cognito_require_amr_mfa: bool = True`, with the comment: the local Cognito
  enrols users and asks for codes but does not write `amr`, so only the local
  `.env` turns the check off.
- `engineering/api/licensing_api/auth.py:88`, `tests/conftest.py:31`,
  `tests/test_auth.py:21-26,146,159` (the keyword `require_amr_mfa`),
  `tests/test_config.py:43`.
- `engineering/api/.env.example:31-45`: `COGNITO_REQUIRE_AMR_MFA='false'`, and
  the Cognito comment says Floci locally.
- `engineering/infrastructure/justfile:64`: `COGNITO_REQUIRE_AMR_MFA='true'`.

A developer whose `.env` predates this copies the changed lines from
`.env.example`; the README's note on old `.env` files says so.

#### 5. The staff command-line tool

- `engineering/api/staff_cli/settings.py:16`: the endpoint comment reads "the
  local stack points it at the local Cognito".
- `engineering/api/staff_cli/settings.py:18-19`: `USER_SRP_AUTH` proves the
  password without sending it, the only sign-in deployed environments accept.
  The local `.env` sends the password instead, because the tool's SRP library
  leaves out a value the local Cognito requires; the local app client allows
  that sign-in for this tool.
- `engineering/api/.env.example:46-48`: the same reason, in the same words.

No code changes: `sign_in.py` already answers `SOFTWARE_TOKEN_MFA` with the
code the user types, and its tests use botocore's `Stubber`, not the local
Cognito.

### Success Criteria

#### Automated Verification

- [ ] `cd engineering/api && just lint && just test-coverage`
- [ ] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit && pnpm test:coverage`
- [ ] `cd engineering/infrastructure && just check`
- [ ] `git grep -n -e NEXT_PUBLIC_COGNITO_AUTH_FLOW -e cognito_require_mfa -e "COGNITO_REQUIRE_MFA\b" -- engineering ':!engineering/thoughts' ':!engineering/adrs'`
      prints nothing.

#### Manual Verification

- [ ] `just up`; the sign-in page lists 23 emails. Choosing
      `alex.admin@example.org` asks for a code; the code from
      `just totp alex.admin@example.org` reaches the dashboard.
- [ ] The browser's network log shows `InitiateAuth` with
      `"AuthFlow":"USER_SRP_AUTH"`.
- [ ] Signing in as `backfill@example.com` with its temporary password asks for
      a new password, then shows the QR code; a code from an authenticator app
      completes sign-in.
- [ ] A wrong password and a wrong code each show the page's error and leave
      the user on the sign-in page.
- [ ] With `just up` and `just seed demo` running, `just staff login` as
      `kansas.admin@demo.example` signs in with the code from
      `just totp kansas.admin@demo.example`.
- [ ] `just staff create` for a new Kansas staff member puts an invitation in
      `curl -s localhost:9229/_aws/ses`; its temporary password signs in to the
      web application, which asks for a new password and then an authenticator.
- [ ] `just staff resend-invite` for that person adds a second email with a new
      temporary password.
- [ ] `just user reset-mfa` for an enrolled user is accepted by the API, and
      the Worker's log shows `admin_delete_software_token` with
      `UnsupportedOperation`, as the runbook says.

**Implementation Note**: pause after this phase for manual confirmation.

---

## Phase 3: End-to-End Tests

### Overview

The tests answer TOTP challenges, cover enrolment, and run against Floci in CI.

### Changes Required

#### 1. Codes in the tests

**File**: `engineering/e2e/tests/fixtures.ts`
**Changes**:

- `authenticatorCode(email: string): string` and
  `authenticatorCodeForKey(setupKey: string): string` run
  `docker compose -p pa-compact exec -T cognito python3 /opt/local-cognito/totp.py`
  through `execFileSync`. The JSDoc says the local Cognito holds each user's
  authenticator key, and `totp.py` is the one place codes are computed.
- `signIn` fills email and password, then the code
  (`getByLabel("Authentication code")`, button "Continue"), and waits to leave
  `/login`. If "Code not accepted" appears, another test signed in as the same
  user used that code in this 30-second window, and Cognito accepts a code only
  once. The helper then extends the test's timeout by 35 seconds
  (`test.info().setTimeout`), waits for the next window, and signs in again
  once.
- `LOCAL_PASSWORD`'s comment points to `engineering/mocks/cognito/README.md`.

#### 2. Tests

**File**: `engineering/e2e/tests/sign-in.spec.ts`
**Changes**:

- The first test enters a code as a step: "Enter the code from their
  authenticator app".
- The wrong-password test's comment drops the cognito-local sentence.
- New: "A staff member invited by an administrator sets a password and an
  authenticator app, then sees their dashboard": `backfill@example.com` with its
  temporary password, a new password, the setup key read from
  `getByTestId("totp-secret")` with its spaces removed, the code from
  `authenticatorCodeForKey`, then the dashboard. Each page is scanned with
  `expectAccessible`. Floci keeps the enrolment, so the E2E README says a rerun
  of this test needs `just infra`.
- New: "A wrong authentication code is refused, and the user can start over":
  a seeded user, code `000000`, "Code not accepted", then "Start over".

#### 3. CI

**File**: `.github/workflows/e2e.yml`
**Changes**: none expected: the job already runs Compose as `pa-compact`. If the
Compose healthcheck needs longer on the runner, raise its retries.

### Success Criteria

#### Automated Verification

- [ ] `just e2e` passes against Floci locally.
- [ ] The E2E workflow passes on the PR.

#### Manual Verification

- [ ] The product manager can read the new test titles and steps.

**Implementation Note**: pause after this phase for manual confirmation.

---

## Phase 4: ADR-0028 and Docs

### Overview

Record the decision and describe the local Cognito as it now is.

### Changes Required

#### 1. ADR

**File**: `engineering/adrs/0028-floci-as-the-local-cognito.md` (new, with
`/create_adr`). ADR-0027 is taken by PR #299.
**Content**:

- **Context**: the browser signs in with SRP and answers TOTP challenges;
  cognito-local did neither, so both were untested before staging. The table of
  emulators from ADR-0010 and ADR-0025, with Floci's row.
- **Decision**: Floci, pinned by digest, set up by a startup hook to match
  `cognito.tf`; the browser always uses SRP; every seeded user but one is
  enrolled, with codes from `just totp`; the local client also allows password
  sign-in for the staff command-line tool; `COGNITO_REQUIRE_MFA` is renamed
  `COGNITO_REQUIRE_AMR_MFA`, because the local Cognito now requires a code but
  its tokens still do not say one was given.
- **Pros and cons**: Floci (chosen); keeping cognito-local; a stand-in of our
  own; nobody enrolled at startup; a second local client for the tool, which
  the API's audience check refuses.
- **Consequences**: SRP and TOTP are covered locally and in CI; `amr` is
  checked only against a deployed pool (`just up <env>`); `sub`s change when
  `just infra` runs, as the database is reset with them; a rerun of the
  enrolment test needs `just infra`; the local client differs from
  `cognito.tf` by password sign-in; invitations are read from Floci's email
  emulation, not maildev, in Floci's wording; removing an authenticator is
  still tried only against a deployed pool.
- **Related**: this plan; ADR-0010, ADR-0020, ADR-0025, ADR-0026.

The ADR follows the rules for delivered prose in `AGENTS.md`: no ticket keys,
no links into `engineering/thoughts/`.

#### 2. Status lines

- ADR-0010: "Superseded by ADR-0028."
- ADR-0025: "Amended by ADR-0028: local sign-in uses SRP and TOTP against
  Floci; `just up <env>` remains for checking against a real pool."
- ADR-0026: "Amended by ADR-0028: the setting is now `COGNITO_REQUIRE_AMR_MFA`."
- ADR-0020's consequence about `backfill@example.com` stays true; no edit.

#### 3. Docs

- `engineering/mocks/cognito/README.md`: what it is (Floci with the local
  users), the users (`users.json` and the seeds), the password, `just totp`,
  `backfill@example.com`, and how it differs from Cognito: no `amr`, password
  sign-in allowed for the staff tool, invitations read from
  `curl -s localhost:9229/_aws/ses` in Floci's wording, no removing an
  authenticator, users kept until `just infra`.
- `engineering/docs/staff-accounts.md:21-25`: locally, an invitation is not
  emailed; Floci keeps it, and the temporary password is in the text of the
  newest email to that address:

  ```bash
  curl -s localhost:9229/_aws/ses
  ```

  Its wording is the local Cognito's, not the invitation a deployed
  environment sends. Line 19 adds the code from `just totp <email>`.
- `engineering/docs/staff-accounts.md`, "Reset an authenticator app": one
  sentence that the local Cognito cannot remove an authenticator, so locally
  the Worker logs the refusal and retries; try a reset against a deployed
  environment.
- Root `README.md:90-95`: sign in as a user in `users.json`, with the code from
  `just totp <email>`; the note on old `.env` files names the changed lines.
- `engineering/docs/architecture.md:123`: Floci, with SRP and TOTP.
- `engineering/docs/demo.md:17`: the code from `just totp`.
- `engineering/docs/security/infrastructure.md:99-102`: the local Cognito asks
  for codes but writes no `amr`, so `COGNITO_REQUIRE_AMR_MFA='false'`.
- `engineering/e2e/README.md:4,40`: Floci, SRP, TOTP, `users.json`.
- `product/backlog/mvp-jira-tickets.md:74`: Floci in place of cognito-local.

### Success Criteria

#### Automated Verification

- [ ] `pre-commit run --files <changed docs>` passes.
- [ ] `git grep -n -i "cognito-local" -- . ':!engineering/thoughts'` prints only
      ADR-0010, ADR-0025, and ADR-0028.

#### Manual Verification

- [ ] Every command the README and the mock's README show is run.
- [ ] `/copy-editor:copy-edit` and `/csg-review` pass on the change.

---

## Testing Strategy

### API Tests

- `test_auth.py`: a token without `mfa` in `amr` is refused with `401
  MFA_REQUIRED` when `require_amr_mfa=True`, and accepted when it is `False`
  (renamed keyword, same tests).
- `test_config.py`: `cognito_require_amr_mfa` defaults to `True`.

### Client Unit Tests

- `auth.test.ts`: `signIn` uses `USER_SRP_AUTH`.
- `devSignIns.test.ts`: emails sorted from `Attributes`; a user without an
  email is left out; a non-OK response throws.

### E2E Tests

- Golden path: a seeded user signs in with a code.
- Invited staff: new password, enrolment, dashboard.
- Error paths: a wrong password; a wrong code.

### Manual Testing Steps

1. `just infra`, `just up`; sign in from the list with `just totp`.
2. Sign in as `backfill@example.com`, enrol with a real authenticator app, sign
   out, and sign in again with its code.
3. `docker compose -p pa-compact restart cognito`; sign in again as the same
   user without a 403.
4. The staff tool's `login` signs in with `USER_PASSWORD_AUTH` and a code from
   `just totp`; `just staff create` puts an invitation in `/_aws/ses`.

## Security Impact Assessment

Not applicable to production data: the change is to local tooling and the
browser's choice of sign-in flow. The local users, their shared password, and
their authenticator keys are local values in a Docker volume on the
developer's machine or the CI runner; none is real, none is committed, and none
reaches a deployed environment. The browser now always proves the password with
SRP, so no build can send it to Cognito, where before a misconfigured build
could choose password sign-in. The deployed app client still allows only SRP
and refresh.

## Dates and Deadlines

Not applicable. TOTP's 30-second window is computed by `totp.py` from Unix
time, which has no time zone.

## Migration Notes

Not applicable: no schema change.

## Documentation Updates

ADR-0028; status lines of ADR-0010, ADR-0025, ADR-0026; the mock's README; root
README; `architecture.md`; `demo.md`; `security/infrastructure.md`;
`staff-accounts.md`; the staff tool's setting comments; the E2E README; the
backlog's local-stack line. Floci is named in the PR for the
Commission's consent.

## Performance Considerations

Floci starts in under a second; the hook makes about 140 calls for 23 users.
The E2E helper adds one `docker compose exec` per sign-in, and at most one
30-second wait when two tests sign in as the same user in the same window.

## References

- Jira: SCRUM-243, SCRUM-196
- Merged: #299 (staff command-line tool). Revised for Floci after this
  merges: #312 (SCRUM-106 plan)
- Floci: [Cognito](https://floci.io/floci/services/cognito/),
  [startup hooks](https://floci.io/floci/configuration/initialization-hooks/),
  [settings](https://floci.io/floci/configuration/environment-variables/)
- Similar mocks: `engineering/mocks/fsmb/`, `engineering/mocks/nccpa/`
