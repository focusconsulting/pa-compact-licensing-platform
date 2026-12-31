# Staff Accounts

State and Commission staff accounts are managed from the command line with `just staff` and `just user`. There is no screen for it. The tool signs you in as yourself, with your password and authenticator code, and calls the [staff routes](roles-and-permissions.md#staff-accounts). The API decides what you may do: a state administrator manages only their own state's staff, and everything you change is written to the audit log under your name.

Run every command on this page from the repository root, except those under [Create the first system operator](#create-the-first-system-operator), which run from `engineering/infrastructure`.

## Before you start

Locally, start the system, and in a second terminal add the demo users:

```bash
just up
```

```bash
just seed demo
```

Then sign in as one of them, such as `kansas.admin@demo.example` ([`demo.md`](demo.md)), with `Local-Passw0rd!` and the code from:

```bash
just totp kansas.admin@demo.example
```

Locally, an invitation is not emailed: the Cognito mock ([`engineering/mocks/cognito`](../mocks/cognito/README.md)) keeps it instead. The newest email to the new person's address holds their temporary password:

```bash
curl -s localhost:9229/_aws/ses
```

Its wording is the Cognito mock's, not that of the invitation a deployed environment sends.

Against a deployed environment, the tool reads the environment's Cognito pool, its address, and its site password if it has one. For that you need:

- the [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), with credentials for the environment's account
- [OpenTofu](https://opentofu.org/docs/intro/install/)
- [`jq`](https://jqlang.org/download/)

Name the environment before the command:

```bash
just env=staging staff ...
```

You must have signed in to the web application at least once, to choose your password and set up your authenticator app.

Each command prints the account as it now is. A refusal prints the API's reason and exits with status 1.

## Sign in

Before running any other command, sign in with your email, password, and authenticator code:

```bash
just staff login
```

The sign-in lasts 10 minutes, and the command prints the time it expires. From a minute before that time, the other commands refuse to run until you sign in again.

The sign-in is kept in a file in `~/.cache/pa-compact-staff/` that only you can read, one for each environment. Anyone who copies that file can act as you until it expires, so sign out when you finish:

```bash
just staff logout
```

Against a deployed environment, name it in both commands, as in `just env=staging staff login`.

## Create the first system operator

Every command needs someone to sign in, so a new environment starts with one system operator (`admin`) created by a command run against the environment. Locally, `just up` already adds several, such as `alex.admin@example.org`.

You need the same tools as for any deployed environment ([Before you start](#before-you-start)), with AWS credentials that are allowed to run ECS tasks.

1. Go to the infrastructure directory from the repository root:

   ```bash
   cd engineering/infrastructure
   ```

2. If the environment is paused, resume it:

   ```bash
   just resume staging
   ```

3. Create the system operator. Give the environment, the person's email, given name, and family name, quoting a name that has a space:

   ```bash
   just create-operator staging maria.delarosa@example.org Maria "de la Rosa"
   ```

The command creates the account as the system user, writes `user.created` to the audit log, and the Worker emails the person an invitation with a temporary password. It refuses an email that already has an account.

Once the person has signed in to the web application, chosen a password, and set up an authenticator app, they create Commission accounts from the repository root, with `just env=staging staff create`.

## Set up a state's first administrator

A Commission staff member (`compact_admin`) creates the first `state_admin` in a state:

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

Commission staff can reset any state staff member, any other Commission staff member, or any PA, without naming a state:

```bash
just user reset-mfa sam.lee@ks.example.gov
just user reset-mfa pat.morgan@example.com
```

The PA sets up a new authenticator app the next time they sign in.

Locally, the reset works as it does in a deployed environment. `just totp` still prints codes for the authenticator app that was removed, so the person sets up the new one in a real authenticator app.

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

Each change is in the audit log as `user.created`, `user.invite_resent`, `user.permissions_changed`, `user.deactivated`, or `user.mfa_reset`, with you as the actor. Commission staff can list them from the audit route. Locally, after `just staff login`:

```bash
curl -H "Authorization: Bearer $(cat ~/.cache/pa-compact-staff/local_licensing.token)" \
  "http://localhost:8000/api/commission/audit?action=user.created"
```
