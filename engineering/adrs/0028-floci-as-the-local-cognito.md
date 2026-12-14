---
category: architecture
status: proposed
date: 2026-12-14
---

# ADR-0028: Floci as the Local Cognito

## Status

Proposed. Supersedes [ADR-0010](0010-local-sign-in-uses-password-auth.md). Amends [ADR-0025](0025-local-totp-against-the-staging-pool.md) and [ADR-0026](0026-totp-required-at-every-sign-in.md).

## Date

2026-12-14

## Context

In every deployed environment, the browser signs in to Cognito with Secure
Remote Password (SRP), which proves the password without sending it, and
then answers Cognito's request for a code from an authenticator app (TOTP):
it enrols the app at a user's first sign-in, and sends a code at every
sign-in after that.

The local stack used cognito-local, which supports neither. The browser
sent the password itself, through a setting only the local `.env` turned
on, and no one was asked for a code. So a regression in either step showed
up first on staging, or when a developer signed in against staging's pool
with `just up staging`.

The emulators compared when the local stand-in was first chosen, and when
TOTP was added, with Floci's row added:

| Emulator | SRP | Enrolment at sign-in | Code at sign-in | `amr` |
|---|---|---|---|---|
| cognito-local | No | No | For a user already enrolled | No |
| moto | Fake: any password signs in | Only after a new password | One key shared by every user | No |
| Magnito | Yes, but `sub` is not a UUID | Unconfirmed | Yes | No |
| Floci 2.6 | Yes | Yes | Yes, each code accepted once | No |

Floci is an open-source (MIT) emulator of AWS services, run as one Docker
image. Signing in with the client's own `src/lib/auth.ts` against a Floci
pool set up as `cognito.tf` sets up Cognito, SRP, the new-password step,
enrolment, the code at sign-in, a reused code, and a wrong password each
behaved as Cognito does, and the API accepted the tokens. Two differences
remain: its ID tokens have no `amr` claim, which says how the user signed
in, and it requires the sign-in session with the SRP password proof, which
the staff command-line tool's library does not send
([ADR-0027](0027-pycognito-for-command-line-sign-in.md)).

## Decision

1. **Floci is the local Cognito**, under `just infra`, `just up`, and the
   end-to-end tests in CI. It runs from its published image, pinned by
   digest, in `engineering/mocks/cognito/`.
2. **A startup script sets it up as `cognito.tf` sets up Cognito**: users
   sign in by email, only an administrator creates them, the password
   policy, TOTP required, and an app client without a secret. The pool and
   client keep the IDs the `.env.example` files name.
3. **The browser always signs in with SRP.** The setting that chose
   another flow is removed, so the browser runs the same code locally and
   deployed.
4. **Every local user but one is enrolled in an authenticator** when Floci
   first starts, with the same calls the browser makes. `just totp <email>`
   prints a user's current code, and the end-to-end tests compute codes
   the same way. `backfill@example.com` keeps a temporary password and no
   authenticator, as a newly invited staff member has.
5. **The local app client also allows password sign-in**, for the staff
   command-line tool only. The browser has no way to choose it.
6. **The API's setting `COGNITO_REQUIRE_MFA` is renamed
   `COGNITO_REQUIRE_AMR_MFA`.** The local Cognito now requires a code, but
   its tokens still do not say one was given, so the local `.env` still
   turns off the API's check of `amr`. The new name says what is turned
   off.

## Pros and cons

### Floci (chosen)

- Good: SRP, the new-password step, enrolment, and the code at sign-in are
  covered locally and in CI.
- Good: no AWS account, and no Cognito code of our own.
- Bad: no `amr`, so the API's check of it is still off locally.
- Bad: a new third-party image in local tooling. It ships in no image that
  is deployed.

### Keeping cognito-local

- Good: nothing to change.
- Bad: SRP and TOTP stay untested until staging.

### A Cognito stand-in of our own

- Good: could issue `amr`.
- Bad: several hundred lines, SRP maths included, maintained for local use
  only and checked only against our own reading of Cognito.

### Floci with no one enrolled at startup

- Good: every local user enrols as a real one would.
- Bad: every developer and every test enrols an authenticator before it can
  sign in, and the codes live only in each one's app.

### A second local app client for the staff tool

- Good: the browser's client would match `cognito.tf` exactly.
- Bad: the API accepts tokens from one client ID only, so the staff tool's
  tokens would be refused.

## Consequences

- SRP and TOTP are exercised by the end-to-end tests on every pull
  request. `amr` is checked only against a deployed pool, with
  `just up <env>`.
- Users and their authenticator keys are kept in a Docker volume until
  `just infra`, which resets the database with them. `just infra` also
  gives Floci new signing keys, so an API that is already running must be
  restarted to sign anyone in.
- Each user's `sub` is new every time `just infra` runs. Seed data does not
  depend on it: a user row is linked to a Cognito account by email at first
  sign-in.
- The end-to-end test of an invited staff member enrols
  `backfill@example.com`, so running it again needs `just infra`.
- The local app client differs from `cognito.tf` by allowing password
  sign-in.
- Locally, an invitation is not emailed. Floci keeps it, in its own
  wording, and `curl -s localhost:9229/_aws/ses` lists it.
- Floci cannot remove a user's authenticator, as cognito-local could not,
  so resetting one is still tried only against a deployed pool.
- Dependabot keeps the image's digest current.

## Related

- [ADR-0010](0010-local-sign-in-uses-password-auth.md): local sign-in used
  password auth (superseded).
- [ADR-0020](0020-development-only-sign-in-list.md): the development-only
  sign-in list, which now reads each user's email attribute.
- [ADR-0025](0025-local-totp-against-the-staging-pool.md): `just up <env>`
  signs in against a deployed pool.
- [ADR-0026](0026-totp-required-at-every-sign-in.md): the API requires
  TOTP.
- [ADR-0027](0027-pycognito-for-command-line-sign-in.md): the staff
  command-line tool's sign-in.
- [`engineering/mocks/cognito/README.md`](../mocks/cognito/README.md).
