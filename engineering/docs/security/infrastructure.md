# Infrastructure security

What protects the running system, and how to operate it. The code is the
`app` component under
[`engineering/infrastructure/iac/`](../../infrastructure/iac/README.md).

## Encryption at rest

Each environment has one customer-managed KMS key, `alias/<env>-licensing-data`
([`kms.tf`](../../infrastructure/iac/components/app/opentofu/kms.tf)), with
yearly rotation. It encrypts:

| What | Where |
|---|---|
| The Aurora cluster, its automated backups and snapshots, and Performance Insights | `rds.tf` |
| The secrets: database credentials, Cognito configuration, SES SMTP credentials | `secrets.tf`, `ses.tf` |
| The API, Worker, jobs, Postgres, and web firewall log groups | `ecs.tf`, `worker.tf`, `rds.tf`, `waf.tf` |
| The alerts topic | `alerting.tf` |
| The ADOT collector's configuration parameter | `ecs.tf` |
| The job schedules | `scheduler.tf` |

Uploaded documents have a key of their own (`alias/<env>-licensing-documents`,
[`documents.md`](../documents.md)), so access to documents is granted
separately from everything else.

Who may use the key is granted by IAM policies on the roles in the module:
the task execution role decrypts the secrets and the parameter, and the
scheduler role decrypts its schedules. The key's own policy admits only the
account, CloudWatch Logs for this environment's log groups, and CloudWatch
alarms publishing to the alerts topic.

One exception: the CloudFront web firewall's log group is always in
`us-east-1`, and a log group can use only a key from its own region. In an
environment outside `us-east-1` it is encrypted with the service's own key.

Scheduling the key for deletion makes the database, its backups, and every
snapshot taken from it unreadable when the waiting period ends. Don't,
except as the last step of retiring an environment, and not while a
snapshot of it is still wanted.

## The database

- **Backups.** Automated backups are kept for `backup_retention_period` days
  (7 to 35; staging keeps 7, prod 35).
- **Logs.** Postgres logs go to CloudWatch for 365 days: connections,
  disconnections, lock waits, DDL, and any statement slower than one second.
  Statements are logged without their bound values
  (`log_parameter_max_length = 0`), because those values may be personal
  information. Don't raise it.
- **Monitoring.** Performance Insights and one-minute enhanced monitoring
  are on.

## Logs and the audit trail

Each environment has one private logs bucket, `<env>-licensing-logs`
([`logs.tf`](../../infrastructure/iac/components/app/opentofu/logs.tf)).
Objects expire after 400 days.

| Prefix | What | Written by |
|---|---|---|
| `cloudfront/` | Every request to the site and the API | CloudFront |
| `alb/` | Every request the load balancer forwarded | The load balancer |
| `s3/<bucket>/` | Every request to the client and documents buckets | S3 |
| `cloudtrail/` | The audit trail below | CloudTrail |

The bucket is encrypted with S3's own key, not the environment's: the load
balancer cannot deliver to a bucket encrypted with a KMS key. It keeps ACLs
on, which no other bucket does, because CloudFront delivers its logs by ACL
grant.

The trail, `<env>-licensing`
([`audit.tf`](../../infrastructure/iac/components/app/opentofu/audit.tf)),
covers every region, validates its log files, is encrypted with the
environment's key, and also goes to the log group `/aws/cloudtrail/<env>-licensing`
for 365 days. It always records every read and write of an uploaded document,
so access to documents is on record outside the application as well as in its
audit log. It records management events (who called which AWS API) when
`cloudtrail_management_events` is on.

Turn the variable off only where another trail in the account already records
management events, since a second copy is charged per event. Know what that
other trail covers first: an environment that must show who read what in AWS,
or activity in every region, keeps the variable on.

Request logs elsewhere: the web firewalls log to `aws-waf-logs-<env>-licensing-*`
with the `Authorization` and `Cookie` headers redacted.

## Sign-in

Staff and PAs sign in on separate Cognito user pools (`cognito.tf`). Only an
administrator can create a staff account. PAs create their own where the
environment's `pa_self_signup_enabled` is on, and confirm their email with a
code first.

Every sign-in needs a password and a code from an authenticator app. A user
without one is asked to add one at their next sign-in, and has 15 minutes
between sign-in steps to do it.

Signing in, resetting a password, and confirming a code answer an email with
no account the way they answer a wrong password or code.

The API refuses a token with `401 MFA_REQUIRED` unless Cognito says the user
gave a code (`amr` includes `mfa`), and with `401 INVALID_TOKEN` unless the
token was issued by one of the environment's two pools
([`auth.py`](../../api/licensing_api/auth.py)).

Locally, the Cognito stand-in asks for a code but does not set `amr`, so
[`engineering/api/.env.example`](../../api/.env.example) turns the API's code
check off with `COGNITO_REQUIRE_AMR_MFA='false'`. `just up <env>` signs in
against that environment's pool and turns it back on.

## Idle sign-out

A signed-in person is signed out after 10 minutes without input, with a
warning at 9 minutes 30 seconds that lets them stay signed in. Tokens last 10
minutes, and the client renews them only while the person is active
([`IdleSignOut.tsx`](../../client/src/components/IdleSignOut.tsx),
[`activity.ts`](../../client/src/lib/activity.ts)). A request after 10 idle
minutes therefore carries an expired token, which the API refuses with `401`.
The token that renews a session lasts 12 hours and is revoked at sign-out.

## Rate limits

The web firewall in front of CloudFront counts requests from one address over
five minutes (`waf.tf`): 300 to `/api/public/`, and 2,000 to `/api/` as a
whole. Past either, it answers for the API with `429`, `Retry-After: 300`, and
the API's own error body, `{"code": "RATE_LIMITED", "details": [...]}`, so the
client reads it like any other error. An alarm fires when a limit blocks 100
requests in five minutes.

The firewall in front of both Cognito pools allows 200 sign-in requests from
one address, counted across the two. Past that it blocks the request with the
firewall's standard `403`. It sends no error body of the API's, because the
sign-in code in the client reads only Cognito's own errors.

There is no rate limit locally, and the API never sends a `429` itself.

## The site password

Where `site_password_protected` is on, CloudFront serves nothing without the
environment's password (`site_access.tf`): the browser asks for it once, with
its own prompt. The username and password are in the secret
`<env>-site-access`:

```bash
aws secretsmanager get-secret-value --secret-id staging-site-access \
  --query SecretString --output text
```

Pages check the password itself. The API cannot, because the client's
`Authorization` header carries the Cognito token, so each page response sets
the cookie `site-access` and API calls are checked for that. A call without it
gets a bare `401` from CloudFront and never reaches the API. To call the API
from a script, send the cookie a browser holds.

Nothing that calls the site without a browser gets through: a payment
processor's webhook or an uptime check needs its own path exempted first. The
Cognito user pool is not behind CloudFront and is not covered.

To change the password, raise `secret_string_wo_version` on the secret's
version and run `tofu apply -replace='random_password.site_access[0]'`.
Everyone is asked again.

## Containers

The API, the Worker, the jobs, and the ADOT collector run with read-only root
filesystems: nothing in an image can be changed at run time. What must be
written goes to memory (`/dev/shm`): the API's TLS certificate and key
([ADR-0019](../../adrs/0019-tls-between-load-balancer-and-api.md)),
gunicorn's heartbeat files, and anything a library puts in `TMPDIR`. Code
that needs to write a file writes it there, and keeps it small: `/dev/shm`
counts against the task's memory.

The task role may write only to the metrics log group and X-Ray, and read
and write the documents bucket. Its security group lets it reach Postgres,
HTTPS, and SES's SMTP port, and nothing else.

## `deletion_protection`

One variable guards what would block a teardown or lose data in one. It
defaults to `true`.

| With it on | With it off |
|---|---|
| The Aurora cluster cannot be deleted | It can |
| Deleting the cluster first takes a final snapshot, `<cluster>-final` | No final snapshot |
| The load balancer cannot be deleted | It can |
| The logs bucket must be emptied by hand before it can be deleted | A teardown empties it |

Staging turns it off, because staging is spun up and torn down by design and
holds nothing that must survive. Any environment that holds real data leaves
it on.

### Retiring an environment that has it on

1. Open a pull request that sets `deletion_protection = false` in the
   environment's `app.tfvars`, and have it reviewed: this is the step that
   makes the data deletable.
2. `just apply app <env>`.
3. If the data must be kept:
   1. Take a manual snapshot; with protection off, destroying the cluster
      takes none.
   2. Keep its key. The snapshot is encrypted with the environment's key,
      which the destroy would schedule for deletion. In the `app` component,
      run `tofu state rm aws_kms_key.data` so the destroy leaves the key in
      the account.
4. `tofu destroy` the `app` component, then `ecr`.
5. When a kept snapshot is no longer needed, delete it, then schedule its
   key for deletion by hand; nothing manages the key any more.
