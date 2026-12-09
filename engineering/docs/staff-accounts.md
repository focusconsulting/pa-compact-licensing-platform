# Staff Accounts

State and Commission staff accounts are managed from the command line with `just staff` and `just user`. There is no screen for it. The tool signs you in as yourself, with your password and authenticator code, and calls the [staff routes](roles-and-permissions.md#staff-accounts). The API decides what you may do: a state administrator manages only their own state's staff, and everything you change is written to the audit log under your name.

Run the commands from the repository root.

## Before you start

Locally, start the system, and in a second terminal add the demo users:

```bash
just up
```

```bash
just seed demo
```

Then sign in as one of them, such as `kansas.admin@demo.example` ([`demo.md`](demo.md)), with `Local-Passw0rd!`.

Against a deployed environment, you need AWS credentials for its account and OpenTofu, which the tool uses to read the environment's Cognito pool and address. Name the environment before the command:

```bash
just env=staging staff ...
```

You must have signed in to the web application at least once, to choose your password and set up your authenticator app.

Each command asks for your email, password, and authenticator code, then prints the account as it now is. A refusal prints the API's reason and exits with status 1.

## Set up a state's first administrator

A Commission administrator (`compact_admin`) creates the first `state_admin` in a state:

```bash
just staff create jo.smith@ks.example.gov --state KS --role state_admin \
  --given-name Jo --family-name Smith --grant admin --grant read_private
```

The person receives an email invitation with a temporary password. At their first sign-in they choose a password and set up an authenticator app.

## Add staff

A state administrator adds staff to their own state:

```bash
just staff create sam.lee@ks.example.gov --state KS --role state_staff \
  --given-name Sam --family-name Lee --grant write --grant read_private
```

`--role` is `state_staff` or `state_admin`. Each `--grant` is a permission in the state: `read_private`, `read_ssn`, `write`, or `admin` ([what each allows](roles-and-permissions.md#permissions)).

## Send an invitation again

The temporary password in an invitation expires. If the person never signed in, send them a new invitation:

```bash
just staff resend-invite sam.lee@ks.example.gov --state KS
```

Once the person has signed in, nothing is sent. A deactivated account is refused.

## Change grants

`permit` replaces all of the person's grants in the state with the ones you list. List none to remove them all.

```bash
just staff permit sam.lee@ks.example.gov --state KS --grant read_private
```

The change applies from the person's next request.

## Deactivate an account

```bash
just staff deactivate sam.lee@ks.example.gov --state KS
```

From then on, the API refuses every request the person makes, although they can still sign in.

## Reset an authenticator app

When someone has lost the phone with their authenticator app, removing it lets them set up a new one at their next sign-in. Anyone who can persuade you to run this can take over the account, so first check that the request is genuine:

1. Do not act on the request as it arrived, by email or phone.
2. Call the person back on a phone number your state or the Commission already holds for them, not one given in the request, and confirm they asked.
3. Then run:

   ```bash
   just user reset-mfa sam.lee@ks.example.gov --state KS
   ```

A Commission administrator can reset any state or Commission staff member without naming a state:

```bash
just user reset-mfa sam.lee@ks.example.gov
```

## Commission accounts

The system operator (`admin`) manages Commission accounts. Leave out `--state` and `--role`:

```bash
just staff create pat.morgan@example.org --given-name Pat --family-name Morgan
just staff resend-invite pat.morgan@example.org
just staff permit pat.morgan@example.org --grant read_ssn
just staff deactivate pat.morgan@example.org
```

The only grant for a Commission account is `read_ssn`, which lets them see full Social Security numbers.

## Seeing what changed

Each change is in the audit log as `user.created`, `user.invite_resent`, `user.permissions_changed`, `user.deactivated`, or `user.mfa_reset`, with you as the actor. A Commission administrator can list them:

```text
GET /api/commission/audit?action=user.created
```
