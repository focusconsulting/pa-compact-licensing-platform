# Roles and Permissions

Who can do what in the PA Compact Data System, and how the API checks it. The design is [ADR-0009](../adrs/0009-route-authorization-and-change-context.md); the code is `engineering/api/licensing_api/permissions.py`.

## How a check works

A user has one **role** (`users.role`) and, if they are staff, **grants** for particular states (`users.permissions`). A route asks for one **permission**. The user passes when they hold it:

```text
held in state S = the permissions their role holds everywhere
                + the permissions granted to them in S
```

S is the state in the route's path, such as `KS` in `/states/KS/applications`, or the user's own `state_code` when the path names none. A user with no `state_code` (the Commission roles) holds their `*` grants there.

In a `/states/{state_code}` path the user must first have **standing** in S: S is their `state_code`, or they hold a grant there. Without it they are refused whatever their role holds, so a Kansas user cannot use Missouri's routes, and Commission staff read states only through `/commission` ([ADR-0021](../adrs/0021-state-standing-and-relationship-scoping.md)).

Routes never check a role. To change what a role may do, change `ROLE_PERMISSIONS`, not the routes.

## Roles

| Role | Who | `state_code` | Holds everywhere |
|---|---|---|---|
| `licensee` | A PA. Manages their own profile, applications, payments, and privileges | NULL: a PA signs up before naming a state | `manage_own_record` |
| `state_staff` | A state licensing board employee. What they may do in their state comes from their grants | Their state | `read_general` |
| `state_admin` | State staff who also manage their state's users and settings | Their state | `read_general` |
| `compact_admin` | Commission staff. Read every state, configure the compact, override a privilege | NULL | `read_general`, `read_private`, `compact_admin` |
| `admin` | The system operator: whoever runs the system for the Commission | NULL | `read_general`, `read_private`, `compact_admin`, `system_admin` |

## Signing in

Staff and PAs sign in on separate Cognito user pools, and the pool limits the role. A token from the PA pool belongs only to a `licensee`, and a token from the staff pool never does. A token whose pool does not match the user's role gets `403 USER_NOT_FOUND`, the same answer as an email with no account, so it does not say the email has an account in the other pool.

The API finds the user by the token's `sub`, the ID Cognito gives the account. On a user's first request there is no row with that `sub`:

- A row with the token's email and no `sub`, in a role that matches the pool, is linked: the `sub` is saved on it. Staff are created this way before they first sign in.
- With no such row, a PA-pool token creates the PA: a `licensee` user, an empty practitioner record with its history row, and the `practitioner.registered` event, which sends the welcome email. All are written in one transaction, recorded as made by the system user.
- With no such row, a staff-pool token gets `403 USER_NOT_FOUND`. Staff accounts are only ever created by an administrator.

A user has exactly one role. A person who acts in two capacities, such as a PA who also works for a state board, has a separate account with a separate email address for each, so that every action is recorded against one capacity.

`state_staff` and `state_admin` hold the same permissions from their role; a `state_admin` is given the `admin` grant for their state. No role holds `write`: a state's records change only through a grant for that state, so Commission staff can read any state's records but change none (constitution Principle VII). They configure any state's membership and settings through `compact_admin`.

## Permissions

| Permission | Lets the user | Comes from |
|---|---|---|
| `manage_own_record` | Act on their own practitioner record | Role |
| `read_general` | See the non-private fields of practitioners, licenses, and privileges | Role |
| `compact_admin` | Configure the compact: fees, each state's membership, settings, and going live, report lists, privilege overrides | Role |
| `system_admin` | Operate the system: the `/admin` routes | Role |
| `read_private` | See private fields: date of birth, address, the SSN's last four digits | Grant, or a Commission role |
| `read_ssn` | Reveal a full SSN; every reveal is audited (ADR-0007) | Grant |
| `write` | Change the state's records: licenses, eligibility decisions, privileges, adverse actions | Grant |
| `admin` | Manage the state's staff users, their grants, and the state's settings | Grant |

The [confidentiality tiers](data-model.md#confidentiality-tiers) map onto these: private fields need `read_private`, the full SSN needs `read_ssn`.

## Grants

`users.permissions` maps a state code to the permissions held there. A user may hold grants in more than one state:

```json
{"KS": ["write", "read_private"], "MO": ["read_private"]}
```

A `compact_admin` user who may reveal SSNs holds `{"*": ["read_ssn"]}`. `*` is the only key a Commission staff member holds, `read_ssn` is the only permission granted under it, and it gives no standing in any state. Only a `compact_admin` may hold it.

A value that names no permission matches nothing, so a typo denies rather than allows. So does a permission the role may not be granted (`GRANTABLE_PERMISSIONS`): staff are granted only `read_private`, `read_ssn`, `write`, and `admin` under state codes, and a `compact_admin` only `read_ssn` under `*`. A role's own permissions, such as `compact_admin`, are never granted. Grants are read on every request, so a change takes effect on the user's next request. The [staff routes](#staff-accounts) change them.

## Staff accounts

Staff accounts are created and changed through the API; there is no screen for it. Administrators call these routes with `just staff` and `just user` ([staff accounts](staff-accounts.md)). Each route takes the staff member's email in the request body, and a staff member outside the route's scope returns `404`.

| Routes | Who calls them | Which accounts |
|---|---|---|
| `/states/{st}/staff` | A holder of the `admin` grant in `st` | `state_staff` and `state_admin` whose `state_code` is `st` |
| `/commission/states/{st}/staff` | `compact_admin`, `admin` | The same, in any state |
| `/commission/users` | `compact_admin`, `admin` | Any `licensee`, `state_staff`, `state_admin`, or `compact_admin` |
| `/admin/staff` | `admin` | `compact_admin`, with grants under `*` |

Under each prefix, `POST ''` creates an account, `PUT /permissions` replaces its grants there, `POST /deactivate` refuses its requests from then on, `POST /resend-invite` emails a new invitation to someone who has not yet signed in, for example because their temporary password expired, and `POST /reset-mfa` (not under `/admin/staff`) makes the person set up a new authenticator app at their next sign-in. `/commission/users` has only `POST /reset-mfa`. A new account's grants, and any change to them, must be ones its role may hold (`GRANTABLE_PERMISSIONS`).

Creating an account sends the person an invitation with a temporary password. Each change is written to `audit_log`, naming the caller, as `user.created`, `user.permissions_changed` (with the grants before and after), `user.deactivated`, `user.invite_resent`, or `user.mfa_reset`. A deactivated user can still sign in to Cognito, but every API request they make returns `403 USER_INACTIVE`.

## What the client sees

`GET /api/me` returns `permissions`: everything the user holds in their own state. The client shows each portal's navigation from it ([`navigation.ts`](../client/src/lib/navigation.ts)) and never from `role`. Hiding a link is not a check; the route still is.

## What a permission does not decide

A permission decides whether a user may call a route, not which rows they see. [Documents](documents.md#who-may-see-a-document) lists the scope for each kind of document. A `state_staff` user with `read_private` in Kansas sees only the PAs related to Kansas (Rule 5 §5.6(a)), and a licensee sees only their own record. The route's query applies that scope with the [relationship predicates](platform-contract.md#relationships), and a record outside it returns `404` (constitution Principle II). Which role reaches which route family is the [permission matrix](#permission-matrix).

## Namespaces

Every `/api` route outside `/api/health` sits under the namespace of the people who call it. `licensing_api/routes/__init__.py` assigns each resource router to one, and `tests/test_route_access.py` fails a route that breaks its namespace's rule.

| Namespace | Who calls it | Rule |
|---|---|---|
| `/me` | A PA, for their own record; any user, for their own account | Signed in |
| `/public` | Anyone: verification and published configuration | `public()` |
| `/states/{state_code}` | One state's staff, in the state the path names | `state_param='state_code'` |
| `/commission` | Commission staff, across every state | `compact_admin` |
| `/admin` | The system operator | `system_admin` |
| `/webhooks` | Another service, such as Stripe, that the route identifies by the signature on what it sends | `public()` |

The health checks under `/api/health` are public for the load balancer, so they say only whether the API and database answer. `GET /api/health/ready` answers 503 when the database does not, so the load balancer stops sending requests to that task once two checks in a row, 30 seconds apart, have failed. If every task fails its checks, the load balancer sends requests to all of them. `GET /api/admin/status` gives the system operator the deployed version, environment, uptime, database latency, and newest migration.

`/commission` routes need `compact_admin`, not `read_private`: with no state in the path, `read_private` is checked in the caller's own state, so a state staff member's grant would pass.

## Permission matrix

What each role reaches, by route family, decided in [ADR-0021](../adrs/0021-state-standing-and-relationship-scoping.md). A `/states/{st}` row applies only to a caller with **standing** in `st`: `st` is their `state_code`, or they hold a grant there. Without standing the route returns `403 FORBIDDEN`, whatever the role. **✓** means the role alone passes; **grant** means the user also needs that permission granted in the state (in `*` for a Commission user); **own** means only their own record.

| Route family | Declares | Rows the query returns | `licensee` | `state_staff` | `state_admin` | `compact_admin` | `admin` |
|---|---|---|---|---|---|---|---|
| `/me`: the caller's account | `require()` | The caller | ✓ | ✓ | ✓ | ✓ | ✓ |
| `/me/...`: profile, email change, applications, privilege requests, payments | `manage_own_record` | The caller's practitioner | own | — | — | — | — |
| `/public/...`: verification, live states, fees | `public()` | Public tier only | Anyone, signed in or not | | | | |
| `/states/{st}/practitioners/...`: search, profile, history, documents | `read_general` | [`practitioner_is_related_to_state(st)`](platform-contract.md#relationships) | — | ✓ | ✓ | — | — |
| The private fields in those responses | `read_private` in `st` | Same | — | grant | grant | — | — |
| `/states/{st}/practitioners/{id}`: one PA's record with their private fields, audited | `read_private` | Same | — | grant | grant | — | — |
| `/states/{st}/practitioners/{id}/ssn`: reveal, audited | `read_ssn` | `practitioner_is_related_to_state(st)` | — | grant | grant | — | — |
| `/states/{st}/applications`, `/applications/decided`: the lists of applications to review and of decided ones | `read_general` | `qualifying_license_state_code = st`, once the state has received it | — | ✓ | ✓ | — | — |
| `/states/{st}/applications/{id}`: one application with the PA's private fields, audited | `read_private` | Same | — | grant | grant | — | — |
| `/states/{st}/applications/{id}/...`: verify, request information, decide, withdraw eligibility | `write` | Same | — | grant | grant | — | — |
| `/states/{st}/qualifying-licenses`, `/license-ingestions`: enter, update, upload | `write` | `state_code = st` | — | grant | grant | — | — |
| `/states/{st}/privilege-requests`: remote-state queue and case view | `read_general` | `remote_state_code = st`, once the state has received it | — | ✓ | ✓ | — | — |
| `/states/{st}/privilege-requests/{id}/...`, `/privileges/{id}/...`: issue, deny, change status | `write` | `remote_state_code = st` | — | grant | grant | — | — |
| `/states/{st}/adverse-actions`, `/sii-reports`: read | `read_general` | The practitioner is `practitioner_is_related_to_state(st)` | — | ✓ | ✓ | — | — |
| The same: report, update, lift, close | `write` | Reported by `st` | — | grant | grant | — | — |
| `/states/{st}/settings`: fees, proofs, contacts, practice requirements | `admin` | The state itself | — | grant | grant | — | — |
| `/states/{st}/staff`: create, change grants, deactivate, reset an authenticator | `admin` | Staff whose `state_code` is `st` | — | grant | grant | — | — |
| `/states/{st}/member-contacts`, `/reports`, `/dashboard` | `read_general` | The state's own figures; every member state's contacts | — | ✓ | ✓ | — | — |
| `/commission/...`: every state's records, reports, member contacts, audit log | `compact_admin` | Every state | — | — | — | ✓ | ✓ |
| `/commission/practitioners/{id}/ssn`: reveal, audited | `compact_admin`, then `read_ssn` | Every state | — | — | — | grant | — |
| `/commission/settings`, `/commission/fee`, `/commission/states/{st}`, `/commission/privileges/{id}/deactivate` | `compact_admin` | Every state | — | — | — | ✓ | ✓ |
| `/commission/states/{st}/staff`, `/commission/users/reset-mfa` | `compact_admin` | Every state's staff, and a PA's authenticator | — | — | — | ✓ | ✓ |
| `/admin/staff`: Commission accounts | `system_admin` | `compact_admin` users | — | — | — | — | ✓ |
| `/admin/...` | `system_admin` | | — | — | — | — | ✓ |

## Declaring a route

```python
caller: Annotated[User, require(Permission.WRITE, state_param='state_code')]
```

`require()` with no permission admits any active user; `public()` declares a route anyone may call. A route that declares neither fails `tests/test_route_access.py`. The [platform contract](platform-contract.md#declaring-a-route) has the signatures and error codes.

## Changing roles and permissions

- **What a role may do:** edit `ROLE_PERMISSIONS` and the Roles table above.
- **A new permission:** add it to `Permission`, describe it in the Permissions table above, and give it to a role in `ROLE_PERMISSIONS` or make it grantable in `GRANTABLE_PERMISSIONS`.
- **A new role:** a migration extending the `chk_users_role` constraint, a `Role` member, and entries in `ROLE_PERMISSIONS` and `GRANTABLE_PERMISSIONS`.

`tests/docs/test_roles_and_permissions_doc.py` fails when these tables and the code disagree, and `tests/test_permissions.py` when `require()` does not enforce a cell of the permission matrix. A change to a role or permission affects every route, so it is reviewed as a change to the whole API.
