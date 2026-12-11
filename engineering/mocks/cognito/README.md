# Cognito mock

[cognito-local](https://github.com/jagregory/cognito-local) with a fixed set of
users, so the app signs in locally with no AWS account.

## Users

The users are in [`db/local_licensing.json`](db/local_licensing.json). The API
refuses a signed-in user whose email is not in its `users` table (`403`), so
each user here matches one that a seed in
[`engineering/api/seed/`](../../api/seed/) loads into the database:

```bash
cd engineering/api
just seed        # users.sql: the administrators
just seed demo   # demo.py: state staff and PAs
```

To add a user, add it to both the JSON file and a seed, then run `just infra`,
which rebuilds the mock and deletes all local data.

Every user's password is `Local-Passw0rd!`. The exception is
`backfill@example.com`, whose password is `Temp-Passw0rd!` and who must choose
a new one at first sign-in.

## How it differs from Cognito

- **The password is sent to the mock.** Cognito signs users in with Secure
  Remote Password (SRP), which proves the user knows the password without
  sending it. cognito-local does not support SRP, so
  [`engineering/client/.env.example`](../../client/.env.example) sets
  `NEXT_PUBLIC_COGNITO_AUTH_FLOW=USER_PASSWORD_AUTH`. `USER_PASSWORD_AUTH` is
  Cognito's name for signing in by sending the email and password as they are
  ([ADR-0010](../../adrs/0010-local-sign-in-uses-password-auth.md)).
- **No authenticator code.** Cognito asks for a code from an authenticator app
  (TOTP) and the API refuses a sign-in without one. cognito-local cannot ask
  for the code, so [`engineering/api/.env.example`](../../api/.env.example)
  sets `COGNITO_REQUIRE_MFA='false'`.
- **The sign-in page lists the users.** With `NEXT_PUBLIC_DEV_SIGN_IN_PASSWORD`
  set, as the client's `.env.example` sets it, the sign-in page reads the
  users from the mock and signs in as the one you choose
  ([ADR-0020](../../adrs/0020-development-only-sign-in-list.md)).
- **Changes are not kept.** A changed password lasts until the container is
  recreated.

To sign in with SRP and an authenticator code, use a real Cognito pool:
[Run the whole system locally](../../../README.md#run-the-whole-system-locally).
