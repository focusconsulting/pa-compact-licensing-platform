# Staff Account Provisioning Plan

## Overview

SCRUM-105 lets the people who administer a state, and the Commission, create staff accounts, change their per-state permissions, deactivate them, and reset a lost authenticator, from the command line. There is no staff-management screen at pilot.

The API decides who may do what: new staff routes use `require(...)`, so a `state_admin` is confined to their own state the same way the deferred screen will be. The command-line tool is a thin client that signs its operator in through Cognito (password and TOTP) and calls those routes, so the audit log names the person who acted. Cognito calls (create the user, remove their authenticator) run in the Worker, because a request never calls another service (Principle VI).

The work ships as three stacked pull requests: the Worker side first, so the event catalogue test passes at every step; then the routes; then the command-line tool.

## Related

- **Spec**: [`mvp-ticket-breakdown.md` F-04, D5, §2.4 and §5.1](../../../../../product/backlog/mvp-ticket-breakdown.md); epic 5 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md)
- **Flows**: [FLOW-07 domain event catalogue](../../../../../product/context/flows/07-domain-event-catalogue.md) (`user.invited` moves from deferred to built; `user.mfa_reset` is added)
- **Compact rules**: Rule 4 §4.5 (confidentiality: only authorised staff reach the system), Rule 4 §4.6(a) (a state's access is to its own records)
- **Decisions**: D4 (Cognito pools, TOTP), D5 (roles and per-state permissions); Q-03 (named staff contact per pilot state); §5.1 defers the staff-management UI (U-02) and self-service authenticator recovery
- Jira: SCRUM-105 (epic SCRUM-169); builds on SCRUM-104; blocks SCRUM-115, SCRUM-150
- ADRs: [ADR-0009](../../../../adrs/0009-route-authorization-and-change-context.md), [ADR-0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md), [ADR-0026](../../../../adrs/0026-totp-required-at-every-sign-in.md), [ADR-0010](../../../../adrs/0010-local-sign-in-uses-password-auth.md), [ADR-0017](../../../../adrs/0017-s3-client.md) (boto3 off the event loop); new ADR for pycognito (PR 3)
- **Area**: cross-cutting (api, infrastructure, docs)

## Decisions (2026-12-08)

1. **Thin client over API routes.** The command-line tool signs the operator in and calls the API. Rejected: a tool that connects to the database with an `--as <email>` flag, because anyone who can run it can name any actor, and state employees will never hold AWS credentials.
2. **Deactivation is database only.** `is_active = false`, which `current_user` checks on every request. The Cognito account stays enabled; a deactivated user who signs in gets `403 USER_INACTIVE`.
3. **Cognito sends the invitation**, with our wording from an `invite_message_template`. Cognito only accepts a custom email template when it sends through SES, so the staff pool moves to the SES domain in `ses.tf`. This also removes the default sender's cap of 50 emails a day.
4. **Scope by namespace.**
   - `state_admin` (anyone holding the `admin` grant in a state): that state's staff, under `/states/{state_code}/staff`.
   - `compact_admin`: any state's staff, under `/commission/states/{state_code}/staff`, and authenticator resets for any staff user, under `/commission/users/reset-mfa`.
   - `admin`: Commission accounts (`compact_admin`), under `/admin/staff`.
   - PA (licensee) resets wait for SCRUM-106, which creates the PA pool.
5. **Reset with `AdminDeleteSoftwareToken`.** It removes the user's TOTP device; because the pool requires MFA, Cognito answers the next sign-in with `MFA_SETUP` and the user enrols again. `AdminSetUserMFAPreference` does not remove the device. botocore 1.44.14, already in `uv.lock`, has the operation.
6. **Emails go in request bodies, not paths**, so they stay out of access logs and URLs.
7. **Successful changes are audited; refusals are logged.** Each change writes an `audit_log` row with `before` and `after`. A refused call returns `403`/`404` and appears in the request log, as every refused request does.

## Constitution Check

- **I.** Routes in `routes/staff.py` with Pydantic bodies that forbid unknown fields; queries in `repo/user.py`; errors as `AppError`. The Cognito client follows `storage.py`: boto3 run with `asyncio.to_thread`. pycognito is a new dependency (PR 3): ADR, README dependency table, and named for the Commission's consent.
- **II.** The routes decide. The tool only sends what the operator typed. A user outside the route's state returns `404`.
- **III.** Route tests run end to end against Postgres; Cognito is mocked at its client boundary in tests. 100% coverage, including the tool.
- **IV.** No fake switches. Locally the Worker reaches the Cognito mock through `COGNITO_ENDPOINT_URL`, the same client and code path as AWS. The tool's sign-in flow is a setting (`USER_PASSWORD_AUTH` against the mock, SRP in AWS), as the browser client's already is under ADR-0010.
- **VI.** One transaction per write: the `users` row, an `audit_log` row, and, where Cognito must act, a `domain_events` row. The Worker makes the Cognito call. `users` has no history table; ADR-0009 puts permission changes and deactivations in the audit log as security events, with before and after.
- **VII.** Least privilege: a `state_admin` cannot grant outside their state, and grants stay within `GRANTABLE`. The Worker gets only `cognito-idp:AdminCreateUser`, `AdminGetUser`, and `AdminDeleteSoftwareToken` on the staff pool. The tool keeps tokens in memory only.
- **VIII.** The Worker's Cognito calls log their duration and outcome; failures retry and raise the Worker's existing failed-delivery alarm.
- **IX.** Plan links to F-04 and FLOW-07; the own-state rule cites Rule 4 §4.6(a) where it is encoded.
- **XI.** Docstrings; `engineering/docs/roles-and-permissions.md`; a runbook, `engineering/docs/staff-accounts.md`; the architecture container diagram gains the Worker → Cognito arrow.
- **XII.** New settings in `.env.example`; `just staff` and `just user` recipes run as documented.
- **XIV.** No migration.
- **XV.** Three pull requests, each under 600 lines of production code.

## Current State Analysis

- No code in the API creates or changes a user. `docs/roles-and-permissions.md:59` says a command-line tool will, recording each change as a security event. Seeds (`seed/users.sql`, `seed/demo.py`) are the only way users exist today.
- `users`: `role`, `state_code`, `is_active`, `permissions` (JSONB, `{"KS": ["write", "admin"]}`, Commission grants under `*`), `public_id` (Cognito `sub`, linked by email on first sign-in, `context.py:31-53`). No history table, no `user.*` events.
- `permissions.py`: `require(permission, state_param=)`, `has_standing`, `GRANTABLE` (state roles: `read_private`, `read_ssn`, `write`, `admin`; `compact_admin`: `read_ssn` under `*`).
- `repo/audit_log.py:45` `write_audit_entry(session, ctx, action, entity, before=, after=, reason=)` exists; only `document.downloaded` uses it.
- Cognito: the API only verifies tokens (`auth.py`). No admin client, no IAM `cognito-idp:` permission. The API, Worker, and jobs share `ecs_task_role` (`ecs.tf:85`, `worker.tf:56,89`). The pool is admin-create-only with TOTP required, using Cognito's default sender with no invite template (`cognito.tf:36-61`). The deployed web client allows only SRP sign-in.
- Worker handlers: `@handler('<module>.<action>', EventType.X)` in `events.py`, listed in `handlers.py` `HANDLERS`. `tests/test_event_catalogue.py` fails for an event type with no handler and for one no test names.
- Command-line pattern: argparse `main(argv)` behind a `just` recipe (`jobs.py`, `notifications/preview.py`); tests call `main([...])` and check the exit code (`tests/test_jobs.py`).
- The Cognito mock (cognito-local) supports `AdminCreateUser` (partially), `AdminGetUser`, and `AdminDisableUser`; `AdminDeleteSoftwareToken` is not in its supported list. The mock cannot do SRP or TOTP.

## Desired End State

- `just staff create jo@ks.gov --state KS --role state_staff --given-name Jo --family-name Smith --grant write --grant read_private` creates the user; Cognito emails an invitation; at first sign-in Jo sets a password and enrols TOTP.
- `just staff permit jo@ks.gov --state KS --grant read_private` replaces Jo's grants in Kansas.
- `just staff deactivate jo@ks.gov --state KS` refuses Jo's next request.
- `just user reset-mfa jo@ks.gov` makes Jo enrol a new authenticator at the next sign-in.
- A Kansas `state_admin` running any of these for a Missouri user, or with `--state MO`, is refused.
- `GET /api/commission/audit?action=user.created` lists each change, with the operator as actor.

### Key Discoveries

- `require(Permission.ADMIN, state_param='state_code')` already expresses "holds `admin` in this state" with standing (`permissions.py:134-156`).
- `current_user` links an account only while `public_id` is null (`context.py:43-47`), so creating a row with no `public_id` is all the first sign-in needs.
- `system_context` (`context.py:63`) is the Worker's change context; Worker handlers write as the system user, and the audit actor is the operator, from the route.
- `create_storage` (`storage.py:153`) is the pattern for a boto3 client: credentials from boto3's chain, endpoint from settings.

## What We're NOT Doing

- A staff-management screen (U-02, deferred).
- Disabling the Cognito account on deactivation, or reactivating a user.
- Re-sending an invitation as its own command. A Worker retry of `user.invited` re-sends when the user has not yet signed in.
- Resetting a PA's authenticator (needs SCRUM-106's PA pool).
- Splitting `ecs_task_role` so only the Worker holds the Cognito permissions (follow-up ticket; see Security Impact).
- Caching the operator's tokens between commands; each command signs in.

## Phase 1 (PR 1): the Worker creates Cognito users and removes authenticators

Branch `feature/SCRUM-105-staff-provisioning`.

### Changes

1. **`licensing_api/identity.py`** (new): `create_identity_provider(settings)` returns a small class wrapping a boto3 `cognito-idp` client (endpoint from `cognito_endpoint_url`, region from `cognito_region`, credentials from boto3's chain). Methods, each run with `asyncio.to_thread` and logging duration and outcome:
   - `invite(email)`: `AdminCreateUser` with `email` and `email_verified=true`, `DesiredDeliveryMediums=['EMAIL']`. On `UsernameExistsException`, `AdminGetUser`: if the status is `FORCE_CHANGE_PASSWORD`, call again with `MessageAction='RESEND'`; otherwise the user has signed in, and there is nothing to do.
   - `remove_authenticator(email)`: `AdminDeleteSoftwareToken`; `ResourceNotFoundException` (no device) counts as done.
2. **`repo/domain_event.py`**: `EventType.USER_INVITED = 'user.invited'`, `USER_MFA_RESET = 'user.mfa_reset'`. Payload: `user_id` only.
3. **`licensing_api/accounts.py`** (new): handlers `accounts.invite` (`USER_INVITED`) and `accounts.remove_authenticator` (`USER_MFA_RESET`). Each loads the user by id, skips an inactive one, and calls the provider. Listed in `handlers.py`.
4. **`config.py`**: no new settings; the Worker reads the existing `cognito_user_pool_id`, `cognito_region`, `cognito_endpoint_url`.
5. **Infrastructure** (`iac/components/app/opentofu/`):
   - `worker.tf`: add `COGNITO_USER_POOL_ID` and `COGNITO_REGION` to `worker_environment` (the pool id from the existing secret, as the API task gets it).
   - `cognito.tf`: an `aws_iam_role_policy` on `ecs_task_role` allowing `cognito-idp:AdminCreateUser`, `AdminGetUser`, `AdminDeleteSoftwareToken` on the staff pool's ARN only.
   - `cognito.tf`: `email_configuration { email_sending_account = "DEVELOPER", source_arn = <SES domain identity>, from_email_address = "no-reply@<email domain>" }`, and `admin_create_user_config.invite_message_template` (subject and an HTML body with `{username}`, `{####}`, the sign-in URL, and a line saying they will set up an authenticator app at first sign-in).
   - `ses.tf`: an identity policy letting `cognito-idp.amazonaws.com` send from the domain, limited to this account and pool.
6. **FLOW-07** (`product/context/flows/07-domain-event-catalogue.md`): move `user.invited` to the built table (consumer: Cognito sends the invitation); add `user.mfa_reset` (consumer: the authenticator is removed). `user.deactivated` stays deferred: deactivation emits no event.
7. **`engineering/docs/architecture.md`**: the Worker → Cognito arrow.

### Tests

- `tests/test_accounts.py`: each handler against a fake provider passed in; a replayed event calls the provider once (idempotent on `(event_id, handler)`); an inactive user is skipped.
- `tests/test_identity.py`: the provider against botocore's `Stubber`: create; exists and unconfirmed → resend; exists and confirmed → nothing; no device → done; another error propagates.

### Success criteria

#### Automated verification
- [x] `cd engineering/api && just lint && just test-coverage` at 100%
- [x] `test_event_catalogue.py` passes with both new event types
- [x] `cd engineering/infrastructure && just check`
- [x] `pre-commit run --files product/context/flows/07-domain-event-catalogue.md engineering/docs/architecture.md`

#### Manual verification
- [ ] `just plan app staging` changes the pool in place (no replacement) and adds the policy
- [ ] With `just infra` and `just worker`: insert a `user.invited` event for a seeded user, and see the user in the Cognito mock (`AdminGetUser`). Record whether the mock accepts `AdminDeleteSoftwareToken`; if not, the runbook says resets are tried against staging, and the local delivery fails as AWS would against a missing permission.
- [ ] After `just apply app staging`, a real invitation arrives from `no-reply@<domain>` with our wording (staging SES may only send to verified addresses)

**Pause for manual confirmation before Phase 2.**

---

## Phase 2 (PR 2): staff routes

Branch `feature/SCRUM-105-staff-routes`, stacked on PR 1.

### Changes

1. **`repo/user.py`**: `create_user(session, ctx, *, email, given_name, family_name, role, state_code, permissions)`, `set_grants(session, ctx, user, key, grants)`, `deactivate(session, ctx, user)`, `find_staff(session, email, *, state_code)` (a user whose `state_code` is that state; `None` otherwise, so the route returns `404`). Each sets `updated_by`.
2. **`routes/staff.py`** (new). Bodies forbid unknown fields; `email` is lowercased.
   - `NewStaff {email, given_name, family_name, role: state_staff|state_admin, grants: list[StatePermission]}`; `Grants {email, grants}`; `StaffRef {email}`; response `Data[StaffOut]` (email, names, role, state, active, grants).
   - Shared handlers, mounted on three routers:
     - `states` (`/states/{state_code}/staff`), each route `require(Permission.ADMIN, state_param='state_code')`. Rule 4 §4.6(a) is cited here: a state's administrator manages only that state's staff.
     - `commission` (`/commission/states/{state_code}/staff`), `require(Permission.COMPACT_ADMIN)`; an unknown state code is `404`.
     - `admin` (`/admin/staff`), `require(Permission.SYSTEM_ADMIN)`, for `compact_admin` accounts with `*` grants.
   - `POST ''` create → `201`: `409 USER_EXISTS` when the email is taken (any role, any state; the response names nothing about the existing user beyond that); grants outside `GRANTABLE[role]` → `422`. Writes the user, `audit_log` `user.created` (`after`: role, state, grants), and `USER_INVITED`.
   - `PUT '/permissions'`: replaces the grants under this state's key (`*` under `/admin`). Audit `user.permissions_changed` with `before` and `after`. No event.
   - `POST '/deactivate'`: audit `user.deactivated`. No event. Deactivating an inactive user returns `200` without writing anything.
   - `POST '/reset-mfa'`: audit `user.mfa_reset`, emit `USER_MFA_RESET`.
   - `commission_users` router (`/commission/users`), `require(Permission.COMPACT_ADMIN)`: `POST '/reset-mfa'` for any staff user.
   - A user outside the route's scope is `404 NOT_FOUND`, whether they are in another state or are a licensee.
3. **`routes/__init__.py`**: add the routers to their namespaces.
4. **`errors.py`**: `ErrorCode.UserExists`.
5. **Docs**: `engineering/docs/roles-and-permissions.md` replaces line 59 with the staff routes and who may call them; the permission matrix gains the rows, and `tests/permission_matrix.py` drives them.

### Tests

`tests/test_staff_routes.py`, through the endpoints against Postgres:
- A Kansas `state_admin` creates, permits, deactivates, and resets a Kansas user, and each leaves one audit row with the operator as actor and, for create and reset, one event.
- A Kansas `state_admin` is refused (`403`) under `/states/MO/staff`; a Missouri user under `/states/KS/staff` is `404`; a Kansas `state_staff` without the `admin` grant is `403`.
- A `compact_admin` manages any state's staff, and is refused under `/states/{st}/staff`; resets any staff user under `/commission/users`.
- Only `admin` reaches `/admin/staff`; a grant other than `read_ssn` under `*` is `422`.
- Create: taken email `409`; role `licensee` or `compact_admin` under a state route `422`; grant outside `GRANTABLE` `422`; unknown field `422`.
- A permission change takes effect on the user's next request; a deactivated user's next request is `403 USER_INACTIVE`.
- The route-access test (`test_route_access.py`) covers the new routes.

### Success criteria

#### Automated verification
- [x] `cd engineering/api && just lint && just test-coverage` at 100%
- [x] `just generate` (repo root) regenerates the OpenAPI document and client types with no client errors: `cd engineering/client && pnpm exec tsc --noEmit`
- [x] `pre-commit run --files engineering/docs/roles-and-permissions.md`

#### Manual verification
- [ ] With `just up`, signed in as `kansas.admin@demo.example`, `POST /api/states/KS/staff` from the API docs page creates a user, the Worker creates them in the Cognito mock, and `GET /api/commission/audit` (as an admin) shows the row

**Pause for manual confirmation before Phase 3.**

---

## Phase 3 (PR 3): the command-line tool

Branch `feature/SCRUM-105-staff-cli`, stacked on PR 2.

### Changes

1. **ADR: pycognito for command-line sign-in.** The deployed web client allows only SRP sign-in, which boto3 does not implement; pycognito does, and answers the TOTP challenge. Rejected: enabling password sign-in on a client (removed deliberately in epic 1), a second app client for the tool, pasting a browser token. Named for the Commission's consent (SOW §7.5).
2. **`engineering/api/staff_cli/`** (new package, outside `licensing_api` so it is not in the API image; covered by `just typecheck` and coverage):
   - `__main__.py`: argparse with subcommands. `python -m staff_cli staff create|permit|deactivate ...` and `python -m staff_cli user reset-mfa <email>`. `--state` names the state; without it, `create`, `permit`, and `deactivate` act on Commission accounts (`/admin/staff`).
   - `sign_in.py`: prompts for email, password (`getpass`), and the TOTP code. `COGNITO_AUTH_FLOW=USER_SRP_AUTH` uses pycognito; `USER_PASSWORD_AUTH` (the mock) uses boto3 `initiate_auth`. A `NEW_PASSWORD_REQUIRED` or `MFA_SETUP` challenge stops with "Sign in to the web application first to set your password and authenticator app." The ID token stays in memory.
   - `client.py`: httpx against `API_BASE_URL`. Calls `/api/me` first; a `compact_admin` or `admin` with `--state` uses `/commission/states/{st}/staff`, anyone else `/states/{st}/staff`; `reset-mfa` without `--state` uses `/commission/users/reset-mfa`. Prints the result, or the API's error code and details, and exits non-zero on failure.
3. **`engineering/api/justfile`**: `staff *args` and `user *args`, run as `uv run --env-file {{env-file}} python -m staff_cli ...`. Root `justfile` delegates to them. For an AWS environment, `just staff ... ` takes `env=staging`, reading the pool, client, and API URL from `just cognito-env <env>` (`engineering/infrastructure/justfile`), extended with `API_BASE_URL`.
4. **`pyproject.toml`**: pycognito in a `cli` dependency group, installed by `uv sync` locally and not in the image; `engineering/api/README.md` dependency table.
5. **`.env.example`**: `API_BASE_URL=http://localhost:8000`, `COGNITO_AUTH_FLOW='USER_PASSWORD_AUTH'`.
6. **`engineering/docs/staff-accounts.md`** (new runbook): set up a state's first administrator; add staff; change grants; deactivate; reset an authenticator after checking identity out of band (call back on a number from the state's administrator contacts, not one the requester gives). Linked from the root README's command list.

### Tests

`tests/staff_cli/`: `main([...])` against the API app in process (httpx `ASGITransport`) with sign-in replaced at its boundary: each subcommand's happy path and exit code; the route chosen for each role; an API error printed and exit 1; `MFA_SETUP` stops with the message; an unknown subcommand exits 2.

### Success criteria

#### Automated verification
- [x] `cd engineering/api && just lint && just test-coverage` at 100%, including `staff_cli`
- [x] `pre-commit run --files engineering/docs/staff-accounts.md engineering/api/README.md README.md engineering/adrs/<new ADR>`

#### Manual verification
- [ ] Locally (`just up`): as `kansas.admin@demo.example`, `just staff create`, `permit`, `deactivate` for a Kansas user succeed; with `--state OK` they are refused
- [ ] Against staging (`env=staging`): sign in with SRP and TOTP; create a staff user who receives the invitation, sets a password, and enrols TOTP; `just user reset-mfa` makes them enrol again at the next sign-in
- [ ] Every command in the runbook and README works as written

### Implementation notes (2026-12-09)

- The tool uses a synchronous httpx client. Its tests pass `httpx.MockTransport`, which forwards each request to the API's `TestClient`, instead of `ASGITransport`: the routes' database session lives on the `TestClient`'s event loop.
- Settings live in `staff_cli/settings.py`. `COGNITO_AUTH_FLOW` defaults to SRP, as the browser client's does.
- `pyproject.toml` installs the `dev` and `cli` groups by default (`[tool.uv] default-groups`); the Dockerfile uses `--no-default-groups`, and `.dockerignore` leaves `staff_cli/` out of the image.
- `just env=<env> staff ...` names a deployed environment (a `just` variable, since the recipes take any arguments). `cognito-env` also exports `COGNITO_AUTH_FLOW='USER_SRP_AUTH'`, `API_BASE_URL` from the `site_url` output (the CloudFront domain answers the API with `502`), and the site password where the environment has one.
- The runbook's re-send step is `just staff resend-invite`; a second `create` is `409 USER_EXISTS`.

## Testing Strategy

### API tests
- Route tests above, against Postgres, with the role × route matrix extended.
- Handler and provider tests with Cognito mocked at the boto3 client.

### E2E tests
None. Provisioning has no screen, so there is no Playwright flow (Principle V covers user flows in `product/context/flows/`). The manual staging run covers sign-in after an invitation and after a reset.

### Manual testing steps
1. `just up`; `just staff create new.ks@demo.example --state KS --role state_staff --given-name New --family-name User --grant write` as the Kansas admin.
2. Check maildev is empty (the mock sends nothing) and the user exists in the mock; sign in as them in the browser with the mock's temporary password.
3. `just staff deactivate new.ks@demo.example --state KS`; the browser's next request shows the inactive error.
4. In staging, repeat with a real address and `just user reset-mfa`.

## Security Impact Assessment

- **Data**: staff identity (email, names), roles, and per-state grants. Grants decide who reaches every confidentiality tier, including `read_ssn` (Restricted).
- **Where it flows**: operator's terminal → API (TLS) → Postgres; Worker → Cognito (email only). Cognito → the staff member's inbox (temporary password, via SES).
- **Protection**:
  - The API enforces scope from the operator's own verified token, with TOTP, never from what the tool claims.
  - A `state_admin` cannot reach another state's users (`404`) or grant outside `GRANTABLE`. `read_ssn` under `*` only by `admin`.
  - Every change is in `audit_log` with before and after, and the actor, readable by the Commission.
  - Emails stay out of URLs. The tool never writes tokens or passwords to disk.
  - No temporary password passes through our database or Worker; Cognito generates and sends it.
- **What could go wrong**:
  - A compromised state administrator account can create accounts in that state. Mitigated by TOTP, the audit log, and deactivation.
  - `reset-mfa` is the account-recovery path an attacker would target. The runbook requires an out-of-band identity check before running it, and each reset is audited.
  - The API task also holds the Cognito permissions, because the API, Worker, and jobs share one task role. The API code never calls them. A follow-up ticket splits the Worker's role.
  - A deactivated user can still sign in to Cognito but gets `403` from every API route (decision 2).

## Dates and Deadlines

Not applicable. The temporary password's 7-day validity is Cognito's (`cognito.tf`), not computed by the system.

## Migration Notes

Not applicable: no schema change. `audit_log` and `users` already hold everything.

## Documentation Updates

- `engineering/docs/roles-and-permissions.md`: staff routes and who may call them (PR 2).
- `engineering/docs/staff-accounts.md`: runbook (PR 3); docs index and root README.
- `engineering/docs/architecture.md`: Worker → Cognito (PR 1).
- FLOW-07 event catalogue (PR 1).
- `engineering/api/README.md`: pycognito in the dependency table; `.env.example` (PR 3).
- New ADR for pycognito (PR 3).

## Performance Considerations

None at pilot scale: a handful of accounts per state, one Cognito call per change.

## References

- Jira: SCRUM-105
- Previous plan: `engineering/thoughts/shared/plans/api/2026-11-17-SCRUM-104-authorization-and-mfa.md`
- Patterns: `licensing_api/jobs.py` (argparse `main`), `licensing_api/storage.py:153` (boto3 client), `licensing_api/notifications/discipline.py` (handlers), `tests/test_jobs.py` (command tests)
- AWS: `AdminDeleteSoftwareToken`, `AdminCreateUser` `MessageAction=RESEND`, Cognito email through SES (`email_sending_account = "DEVELOPER"`)
