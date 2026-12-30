# Cognito mock

[Floci](https://github.com/floci-io/floci), an open-source emulator of AWS
services, with the two user pools that
[`cognito.tf`](../../infrastructure/iac/components/app/opentofu/cognito.tf)
sets up in Cognito: `local_licensing` for staff and `local_pa` for
PAs. It is the one emulator that signs in as Cognito does,
authenticator codes included. It starts with the other local services, on
<http://localhost:9229>; when it first starts,
[`create_local_pool.py`](create_local_pool.py) creates the users. From the
repository root:

```bash
just up
```

## Users

The users in [`users.json`](users.json) must also be in the database, which a
seed in [`engineering/api/seed/`](../../api/seed/) loads. The demo PAs, marked
`"pool": "pa"`, are in the PA pool, and everyone else in the staff pool. The API
refuses a staff-pool user with no row in the database (`403`). A PA with no
row, such as one who creates an account, gets one at their first request.
After adding a user to both, start the local services again. This deletes all
local data. From the repository root:

```bash
cd engineering/api
just infra
```

Every user's password is `Local-Passw0rd!`. At the code prompt, enter the
code their authenticator app would show:

```bash
just totp alex.admin@example.org
```

`backfill@example.com`, marked `invited`, has the temporary password
`Temp-Passw0rd!` and no authenticator: at first sign-in it chooses a password
and sets up an authenticator app.

## Codes sent by email

Floci sends no email. It keeps every message Cognito would send, including
the code that confirms a new PA's email and the code that resets a password:

```bash
curl -s localhost:9229/_aws/ses
```

## How it differs from Cognito

- **Tokens do not say a code was given** (Cognito's `amr` claim), so
  [`engineering/api/.env.example`](../../api/.env.example) turns off the API's
  check of it with `COGNITO_REQUIRE_AMR_MFA='false'`.
- **The app clients also accept the password itself**, for the startup
  script, which signs each user in to enrol their authenticator, and for the
  staff command-line tool: its sign-in library does not send the sign-in
  session with its password proof, which Floci requires.
- **Invitations are not emailed.** Floci keeps them, in its own wording:
  `curl -s localhost:9229/_aws/ses`.
- **An email with no account is named as one.** Asked to reset the password
  of an email with no account, Floci answers `UserNotFoundException`, where
  Cognito answers as it does for an email with one. The client treats both
  answers the same.
- **A pool closed to new accounts still accepts them.** Floci accepts a
  sign-up even on a pool where only an administrator may create accounts.
- **`just totp` knows only the authenticators created at startup.** After
  `just user reset-mfa`, it prints codes for the authenticator that was
  removed, so set up the new one in a real authenticator app.
- **`just infra` creates the users again**, with new IDs and new signing keys,
  so restart a running API afterwards.
