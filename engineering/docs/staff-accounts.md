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

## Create the first system operator

Every command needs someone to sign in, so a new environment starts with one system operator (`admin`) created by hand. Locally, `just seed` already adds them.

The database accepts connections only from inside the environment's network, so the insert runs as a one-off copy of the scheduled jobs' task, which already has the database credentials. You need AWS credentials allowed to run that task and create Cognito users, OpenTofu, and [`jq`](https://jqlang.org/download/). A paused environment must be resumed first (`just resume <env>` in `engineering/infrastructure`).

Run every step in the same terminal, because each one uses the shell variables set before it.

1. From the repository root, set the environment and the operator's details. Replace the values with your own, and write the email in lowercase, because the database and Cognito both store it as written here:

   ```bash
   environment=staging
   operator_email=pat.morgan@example.org
   operator_given_name=Pat
   operator_family_name=Morgan
   ```

   Nothing in the later steps needs to be edited.

2. Read the environment's names and the network settings the Worker runs with:

   ```bash
   cd engineering/infrastructure
   just init app "$environment"
   cd iac/components/app/opentofu
   cluster=$(tofu output -raw ecs_cluster_name)
   jobs_task=$(tofu output -raw jobs_task_definition_family)
   container=$(aws ecs describe-task-definition --task-definition "$jobs_task" \
     --query 'taskDefinition.containerDefinitions[0].name' --output text)
   network=$(aws ecs describe-services --cluster "$cluster" \
     --services "$(tofu output -raw worker_service_name)" \
     --query 'services[0].networkConfiguration' --output json)
   ```

3. Add the operator's row to `users`. The task receives the details from step 1 as environment variables and passes them to the database as query parameters, never as part of the SQL text:

   ```bash
   insert_operator=$(cat <<'PY'
   import os
   import psycopg2
   from licensing_api.config import settings

   email = os.environ['OPERATOR_EMAIL']
   connection = psycopg2.connect(settings.sync_db_url)
   with connection, connection.cursor() as cursor:
       cursor.execute(
           """INSERT INTO users (email, given_name, family_name, role, created_by)
           SELECT %s, %s, %s, 'admin', id FROM users WHERE email = 'system@pa-compact.invalid'
           ON CONFLICT (email) DO NOTHING""",
           (email, os.environ['OPERATOR_GIVEN_NAME'], os.environ['OPERATOR_FAMILY_NAME']),
       )
       if cursor.rowcount == 0:
           raise SystemExit(f'{email} already has an account')
   print('Added the system operator', email)
   PY
   )
   overrides=$(jq -n --arg container "$container" --arg code "$insert_operator" \
     --arg email "$operator_email" --arg given "$operator_given_name" \
     --arg family "$operator_family_name" \
     '{containerOverrides: [{name: $container, command: ["python", "-c", $code],
       environment: [{name: "OPERATOR_EMAIL", value: $email},
                     {name: "OPERATOR_GIVEN_NAME", value: $given},
                     {name: "OPERATOR_FAMILY_NAME", value: $family}]}]}')
   task=$(aws ecs run-task --cluster "$cluster" --task-definition "$jobs_task" \
     --launch-type FARGATE --network-configuration "$network" --overrides "$overrides" \
     --query 'tasks[0].taskArn' --output text)
   aws ecs wait tasks-stopped --cluster "$cluster" --tasks "$task"
   aws ecs describe-tasks --cluster "$cluster" --tasks "$task" \
     --query 'tasks[0].containers[0].exitCode'
   ```

   The last command prints the task's exit code. `0` means the row was added. Anything else is explained in the log group `/ecs/licensing/<environment>/jobs`.

4. Create the person in Cognito, which emails them an invitation with a temporary password:

   ```bash
   aws cognito-idp admin-create-user --user-pool-id "$(tofu output -raw cognito_user_pool_id)" \
     --username "$operator_email" \
     --user-attributes Name=email,Value="$operator_email" Name=email_verified,Value=true \
     --desired-delivery-mediums EMAIL
   ```

Once they have signed in to the web application, chosen a password, and set up an authenticator app, they can create Commission accounts with `just env=<environment> staff create`. No one signed in to create this account, so the audit log has no entry for it.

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
