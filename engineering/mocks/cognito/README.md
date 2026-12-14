# Cognito mock

[Floci](https://github.com/floci-io/floci), an open-source emulator of AWS
services, with a user pool set up as
[`cognito.tf`](../../infrastructure/iac/components/app/opentofu/cognito.tf)
sets up Cognito. It is the one emulator that signs in as Cognito does,
authenticator codes included. `just infra` and `just up` start it on
<http://localhost:9229>; when it first starts,
[`create_local_pool.py`](create_local_pool.py) creates the users.

## Users

The users in [`users.json`](users.json) must also be in the database, which a
seed in [`engineering/api/seed/`](../../api/seed/) loads; the API refuses
anyone else (`403`). After adding one to both, run `just infra`.

Every user's password is `Local-Passw0rd!`. At the code prompt, enter the
code their authenticator app would show:

```bash
just totp alex.admin@example.org
```

`backfill@example.com`, marked `invited`, has the temporary password
`Temp-Passw0rd!` and no authenticator: at first sign-in it chooses a password
and sets up an authenticator app.

## How it differs from Cognito

- **Tokens do not say a code was given** (Cognito's `amr` claim), so
  [`engineering/api/.env.example`](../../api/.env.example) turns off the API's
  check of it with `COGNITO_REQUIRE_AMR_MFA='false'`.
- **The app client also accepts the password itself**, for the staff
  command-line tool: its sign-in library does not send the sign-in session
  with its password proof, which Floci requires.
- **Invitations are not emailed.** Floci keeps them, in its own wording:
  `curl -s localhost:9229/_aws/ses`.
- **An authenticator cannot be removed**, so `just user reset-mfa` fails
  locally.
- **`just infra` creates the users again**, with new IDs and new signing keys,
  so restart a running API afterwards.
