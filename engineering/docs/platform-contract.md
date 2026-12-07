# Platform Contract

The functions every feature calls to record a change and declare a route, and their signatures. Decided in [ADR-0009](../adrs/0009-route-authorization-and-change-context.md). Changing a signature here is a platform change: it needs the technical lead's review.

This page is not for business logic. How an application, privilege request, or privilege moves, and who may move it, is not described here.

## Recording a change

A write validates, then changes its rows, writes a history row and an event, and commits once (constitution Principle VI). Nothing sends email or cascades inside the request: handlers do that later.

```python
before = history.snapshot(license)
license.state_reported_status = body.status
license.updated_by = ctx.user_id
await history.write_history(session, ctx, license, before=before)
await emit(session, ctx, EventType.QUALIFYING_LICENSE_STATUS_CHANGED, license,
           {'qualifying_license_id': license.id})
await session.commit()
```

History records changes; the audit log records access. A change to a record never writes an audit row. `audit_log.write_audit_entry` is for a staff read of private data or a security event:

```python
await audit_log.write_audit_entry(session, ctx, 'ssn.revealed', practitioner, reason=body.reason)
```

### Context

`licensing_api/context.py`

| Name | Use |
|---|---|
| `ChangeContext(user_id, request_id)` | Passed to every write helper; `user_id` goes into audit columns, history, events, and the audit log |
| `current_user` | FastAPI dependency: the active user the token belongs to, linked by email on first sign-in. Runs once per request |
| `change_context` | FastAPI dependency: the caller's context for this request |
| `system_context(session, request_id=None)` | The Worker's and jobs' context, as the system user |

Request IDs come from `RequestIdMiddleware`: the caller's `X-Request-ID` when it is a short token, otherwise a new one, returned on every response.

### Helpers

| Function | Module | Contract |
|---|---|---|
| `emit(session, ctx, event_type, aggregate, payload=None) -> DomainEvent` | `repo/domain_event.py` | Raises `OutsideTransactionError` with no open transaction. Payload values are IDs, codes, and dates, never PII. `EventType` lists every event the system emits |
| `history.snapshot(entity) -> dict` | `repo/history.py` | Take before changing the entity |
| `history.write_history(session, ctx, entity, *, before, effective_at=None) -> HistoryRecord \| None` | `repo/history.py` | `before=None` for a new row. Writes nothing when nothing changed. Raises `ValueError` for a model with no history table |
| `audit_log.write_audit_entry(session, ctx, action, entity, *, before=None, after=None, reason=None) -> AuditLogEntry` | `repo/audit_log.py` | Reads of private data and security events only. `action` is `<entity>.<verb>`. `before`/`after` are for security events on rows with no history, such as a permission change. Never pass an SSN or an expunged value |
| `handler(name, *event_types)` | `events.py` | Decorator returning a frozen `Handler`; `name` is `<owning module>.<what it does>` and never changes while its deliveries exist |
| `HandlerRegistry(handlers)` | `events.py` | Built by the Worker from a constant tuple; rejects duplicate names |
| `deactivate_privileges(session, ctx, *, practitioner_id, reason, effective_at, note=None, remote_state_code=None) -> list[Privilege]` | `repo/cascade.py` | Deactivates every active privilege of the practitioner, or only those in one remote state, in the caller's transaction: status, reason, `deactivated_at` (`effective_at`), note, one history row and one `privilege.deactivated` event each. Already inactive privileges keep their first reason |
| `dispatch_events(session_factory, registry, *, batch_size=100) -> int` | `worker.py` | Fans new events out to a delivery per registered handler, then runs up to `batch_size` due deliveries, each in its own transaction ([ADR-0012](../adrs/0012-outbox-dispatcher.md)). Returns the number attempted. Tests drain the outbox by calling it |
| `notify(session, ctx, *, template, recipient_email, recipient_user_id=None, context, idempotency_key) -> Notification` | `repo/notification.py` | Queues one email as a `pending` row; the Worker sends it. A repeated key queues nothing and returns the first row. Called from handlers, not routes. Copies the address at call time |

A handler is `async def run(session, ctx, event) -> None`. The Worker's `dispatch_events` calls it with the system context and the event's request ID, inside a savepoint of a transaction it commits ([ADR-0012](../adrs/0012-outbox-dispatcher.md)): a handler never commits, and when it raises, its writes are rolled back and the delivery is retried, then dead-lettered after five attempts. A query that runs longer than 60 seconds is cancelled and counts as a failure. It must be safe to run twice for the same event, and it must cope with events out of order ([below](#handlers-and-event-order)). A handler that emails queues through `notifications.recipients.queue`, which keys each email `<event_id>:<template>:<address>`, so a retry sends once and one event can email several people.

#### Handlers and event order

Nothing makes events reach a handler in the order they were recorded, even for one aggregate. A failed delivery waits at least 30 seconds while later events are delivered, and two Workers deliver at the same time, so a handler can receive `adverse_action.lifted` before `adverse_action.reported`, or run while another handler changes the same row.

A handler that only reports what happened, such as emailing the PA that a privilege was deactivated, is unaffected: the event is the fact it reports. A handler that decides something from state is not, and is written so the order does not matter:

- **Read current state, not the payload.** The payload is what was true when the event was recorded; the row is what is true now.
- **Lock what the decision reads.** Load the rows with `with_for_update()`, so a handler acting on the same row waits instead of deciding from the same snapshot.
- **Act only while the reason holds.** When the state that justified the action has gone (the privilege is no longer active, the adverse action was lifted), return without writing. That is a successful delivery, not an error.
- **Test both orders.** Deliver the events in the order they were recorded and in reverse, and assert the same end state.

A handler that needs strict order for one aggregate cannot be built on this dispatcher; it needs a new ADR.

#### Renaming or removing an event type

Stored events keep their type forever, and the dispatcher does not run a handler for an event whose type is no longer in `EventType`: it logs `outcome=dead_lettered` and moves on. So a rename or removal takes two releases:

1. Add the new type, emit it instead of the old one, and subscribe handlers to both. The old type stays in `EventType`.
2. Once every event of the old type is delivered, remove it from `EventType`, and add it to `_RETIRED_EVENT_TYPES` in `tests/test_events.py`. Ship a migration that stops the release while any are still in flight:

```sql
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM domain_events e
        WHERE e.type = '<old type>'
          AND (
              e.dispatched_at IS NULL
              OR EXISTS (
                  SELECT 1 FROM domain_event_deliveries d
                  WHERE d.event_id = e.event_id AND d.handled_at IS NULL
              )
          )
    ) THEN
        RAISE EXCEPTION '<old type> events are still being delivered';
    END IF;
END
$$;
```

A dead-lettered delivery counts as in flight: replay or delete it first.

## Declaring a route

`licensing_api/permissions.py`. Every `/api` route declares who may call it, and sits under a persona namespace (`/me`, `/public`, `/states/{state_code}`, `/commission`, `/admin`) whose rule its declaration meets; `tests/test_route_access.py` fails on one that does not. A resource router carries only its own prefix and is listed under its namespace in `licensing_api/routes/__init__.py`. What each role, permission, and namespace means is in [Roles and Permissions](roles-and-permissions.md).

```python
# applications.router, listed under '/states/{state_code}': GET /api/states/{state_code}/applications
@router.get('/applications', name=..., description=...)
async def list_applications(
    state_code: str,
    caller: Annotated[User, require(Permission.READ_PRIVATE, state_param='state_code')],
    query: Annotated[PageQuery, page_query('submitted_at', 'status', default_sort='-submitted_at')],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Paged[ApplicationOut]:
    rows, total = await paginate(session, applications_in_state(state_code), query,
                                 {'submitted_at': col(...), 'status': col(...)}, tiebreaker=col(...id))
    return Paged(data=[ApplicationOut.model_validate(r) for r in rows], page=query.page_of(total))
```

| Name | Contract |
|---|---|
| `require(permission=None, *, state_param=None)` | Yields the caller's `User` (from `current_user`). The caller passes when they hold `permission` through their role or as a grant in the route's state: the `state_param` path state, or their own. A `state_param` state also needs standing: it is the caller's `state_code`, or they hold a grant there. With no `permission`, any active user with standing passes. Unknown user `403 USER_NOT_FOUND`, inactive `403 USER_INACTIVE`, no standing or missing permission `403 FORBIDDEN` |
| `public()` | For a route anyone may call, signed in or not; use in `dependencies=[...]` |
| `Permission` | What a route asks for. `manage_own_record`, `read_general`, `compact_admin`, `system_admin` come from a role; `read_private`, `read_ssn`, `write`, `admin` are granted per state in `users.permissions` (the Commission roles also hold `read_private` everywhere) |
| `ROLE_PERMISSIONS` | Each role's permissions. A role is never checked directly: change what a role may do here, not in routes |

`require` decides who may call a route, not which rows they see: a record outside the caller's scope is filtered by the route's query and returns `404` (constitution Principle II). Which role reaches which route family is the [permission matrix](roles-and-permissions.md#permission-matrix).

A route that needs two permissions, such as the Commission SSN reveal, declares the namespace's permission on its router and the second on the route. A route that returns private fields only to some callers decides it with `held_permissions(caller, st)`, not with a second route.

### Relationships

`licensing_api/repo/scope.py`. Each predicate is a `ColumnElement[bool]` correlated on the `practitioner_id` column it is given, which must belong to a table in the query's `FROM`: `select(Practitioner).where(related_to(st, Practitioner.id))`, or `select(PrivilegeRequest).where(related_to(st, PrivilegeRequest.practitioner_id))`. Given a column from any other table, SQLAlchemy adds that table to the subquery, and every row matches. A relationship, once formed, persists: denials, withdrawals, and expiry do not end it ([ADR-0021](../adrs/0021-state-standing-and-relationship-scoping.md)).

| Predicate | True when |
|---|---|
| `has_applied_through(state_code, practitioner_id)` | A participation application names the state as `sql_state_code` and has left `draft` |
| `has_submitted_privilege_request_to(state_code, practitioner_id)` | A privilege request names the state as `remote_state_code` and has been submitted (`submitted_at` is set), which payment approval does: an unpaid request withdrawn after 60 days never reached the state |
| `holds_license_in(state_code, practitioner_id)` | A qualifying license in the state is linked to the practitioner |
| `related_to(state_code, practitioner_id)` | Any of the three: the PAs whose uniform data set the state may see (Rule 4 §4.6(a)) |

An action on one record checks that record's state column, not `related_to`. A Kansas user can read a PA whose SQL is Kansas and who holds a privilege in Missouri, but can decide only the application whose `sql_state_code` is `KS`.

## Response shapes

`licensing_api/responses.py` and `licensing_api/repo/pagination.py`. Errors keep `{"code", "details"}` (`errors.py`).

| Name | Contract |
|---|---|
| `Data[T]` | `{"data": ...}` for one resource |
| `Paged[T]` | `{"data": [...], "page": {"number", "size", "total"}}` for a list |
| `page_query(*sortable, default_sort)` | Reads `?page=` (from 1), `?page_size=` (1–100, default 25), `?sort=field,-field`; an unlisted sort field is `422 VALIDATION_ERROR` |
| `paginate(session, statement, query, columns, tiebreaker) -> (rows, total)` | `columns` maps sort names to columns; `tiebreaker` is a unique column sorted last |

Every `/api` route outside `/api/health` returns `Data`, `Paged`, or no body; `tests/test_responses.py` fails one that does not. Every model a route returns carries an example (`json_schema_extra`), which the Prism mock (`just mock-api`) answers with ([ADR-0013](../adrs/0013-generated-api-client-and-mocks.md)).

## Counting days

`licensing_api/days.py` is the only place feature code counts days (constitution Principle XIII). Calendar days follow [ADR-0006](../adrs/0006-reference-time-zone-and-dates.md); business days skip weekends and federal holidays as observed ([ADR-0011](../adrs/0011-business-days-and-holiday-calendar.md)).

| Function | Contract |
|---|---|
| `compact_today(session) -> date` | Today in the reference time zone, from the same SQL function the status views use |
| `reference_time_zone(session) -> ZoneInfo` | `compact_settings.time_zone` |
| `compact_date_at(instant, time_zone) -> date` | The day an aware instant falls on; a naive datetime is a `ValueError` |
| `add_days(day, days)`, `days_between(start, end)` | Calendar days; `days_between` is 0 for the same day |
| `is_business_day(day)`, `add_business_days(day, days)` | Counting starts the day after `day`, which need not be a business day |

## Signatures the tracks implement

These are fixed here so the tracks build in parallel. Each becomes code, with tests, in the track named. Each track's plan links this page.

### `.3` events, history, audit, the privilege cascade

Implemented: `deactivate_privileges` and `dispatch_events` are in [Helpers](#helpers), the day module in [Counting days](#counting-days), and `GET /commission/audit` lists the audit log for the Commission (`compact_admin`).

### `.4` API rules, client generation, demo seed

Builds on `require`, `public`, `route_access`, `Data`, `Paged`, `page_query`, and `paginate`. Adds the persona routers (`/me`, `/public`, `/states/{state_code}`, `/commission`, `/admin`), a test that every route returns `Data`, `Paged`, or no body, the OpenAPI drift check, the generated client, the Prism mock, `just seed demo`, and moves `/me` to `Data`.

### `.5` worker and notifications

Builds on `handler`, `HandlerRegistry`, `system_context`, `notify`, and `.3`'s `dispatch_events`.

```python
# licensing_api/notifications/sender.py
async def send_pending(
    session_factory: async_sessionmaker[AsyncSession], settings: Settings, *, batch_size: int = 100,
) -> int:
    """Claim pending notifications with FOR UPDATE SKIP LOCKED, render each template, send it over
    SMTP (maildev locally, SES's SMTP interface deployed), and mark it sent or failed with the error.
    Returns the number sent."""
```

Implemented: the Worker process runs `dispatch_events` then `send_pending` until SIGTERM (`just worker`), and `python -m licensing_api.jobs run <name>` runs a scheduled job (`just job <name>`). Templates are Jinja files rendered with a test-system banner outside PROD, sent over SMTP with the standard library ([ADR-0014](../adrs/0014-email-templates-and-smtp.md)). [Notifications](notifications.md) lists which event emails whom; `tests/test_event_catalogue.py` fails an event type with no handler, named owner, or test.

### `.6` documents

Builds on `require` (download permission, with record scoping in the query), `ChangeContext`, `history.write_history` (documents are part of the retained record), and `audit_log.write_audit_entry` (a staff download of a private document is a read that is audited).

| Function | Module | Contract |
|---|---|---|
| `attach_document_to_owner(session, ctx, document, *, owner_type, owner_id=None, owner_key=None) -> None` | `repo/document_owner.py` | Gives an unattached document to its owner in the caller's transaction and writes history; the caller emits its own event. Raises `ValueError` if the document is already attached. The caller checks its user may attach it, such as by having uploaded it |
| `get_storage` | `dependencies.py` | FastAPI dependency: the documents bucket (`Storage`), built once at start-up ([ADR-0017](../adrs/0017-s3-client.md)) |

Implemented: upload, scan, scoped details, and download, as [Documents](documents.md) describes. `visible_to_practitioner`, `visible_to_state`, and `visible_to_commission` (`repo/document_scope.py`) are the scope conditions every document query uses.

The Worker runs `check_document_scans(session_factory, storage, *, batch_size=20) -> int` (`scans.py`) in a loop of its own, apart from event delivery and email. It reads the `GuardDutyMalwareScanStatus` tag of each pending document's current version at most every 5 seconds, checks a clean file starts like its type, and records `clean`, `infected`, or `error` with the version, history, and `document.scanned`. No result within 15 minutes is `error`. Each result logs `Document scanned` with `outcome` and `reason`.

### License records and fees

Every qualifying license is written through `record_license`, whether a state's staff enter it or a state sends it by upload or API, so a license entered by hand, uploaded, or sent by API is matched to its PA, recorded in history, and announced by the same events. Not built yet.

| Function | Module | Contract |
|---|---|---|
| `record_license(session, ctx, *, state_code, fields, source, match=None, practitioner_id=None) -> RecordedLicense` | `repo/license_record.py` | Finds the license by `(state_code, fields.license_number)` or creates it, and writes `fields` and `source`. Links it to `practitioner_id` when given, otherwise to the one practitioner `match` identifies. Never creates a practitioner and never moves a linked license to another: a write whose keys name someone else links nothing and returns `link_conflict=True`. Never sets or clears `verified_by`/`verified_at`. In the caller's transaction: one history row; `qualifying_license.recorded` when the license is created or first linked, `.status_changed` when `state_reported_status` changes, and `.renewed` when `expires_on` moves later, each with `qualifying_license_id` and `practitioner_id`. A write that changes nothing writes no history and no event. The caller checks that the user has `write` in `state_code`, or, for a state's system sending licenses by API, that its credential belongs to that state |
| `find_practitioner(session, match) -> int \| None` | `repo/license_record.py` | The one practitioner `match` identifies, or None. An NPI matches `practitioners.npi`. Otherwise the legal first and last name (trimmed, case-insensitive), `date_of_birth`, and `practitioner_ssn.ssn_last4` must all be given and all match. When the NPI and the name, birth date, and SSN digits are all given, they must name the same practitioner. No match, several matches, or a disagreement is None |
| `classify_license_change(previous, updated) -> frozenset[LicenseChange]` | `repo/license_record.py` | Reads a `qualifying_licenses_history` row's `previous` and `updated`: `renewal` when `expires_on` moved later, `deactivation` when the status left `active` or `terminated_on` was set, `reinstatement` when the status returned to `active`, otherwise `other` |
| `fee_in_force(session, *, state_code, fee_type, on) -> int` | `repo/fee.py` | The amount in cents on `on`: the latest row on or before it. With no row, the Commission's fee (`state_code=None`) is 0 and a state's raises `FeeNotSetError`; a state cannot go live without a privilege fee in force |

```python
@dataclass(frozen=True)
class LicenseFields:
    license_number: str
    state_reported_status: LicenseStatus
    status_effective_on: date
    issued_on: date | None
    expires_on: date | None
    is_unrestricted: bool


@dataclass(frozen=True)
class MatchKeys:
    npi: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    date_of_birth: date | None = None
    ssn_last4: str | None = None


@dataclass(frozen=True)
class RecordedLicense:
    license: QualifyingLicense
    created: bool
    linked_by_this_write: bool
    link_conflict: bool
    changes: frozenset[LicenseChange]  # empty when nothing changed


class LicenseChange(StrEnum):
    RENEWAL = 'renewal'
    DEACTIVATION = 'deactivation'
    REINSTATEMENT = 'reinstatement'
    OTHER = 'other'
```

A link forms `holds_license_in` ([Relationships](#relationships)), which opens the practitioner's private record to the license's state, so a match must be exact and unique. The NPI is self-entered and never verified; the state of qualifying license sees the link and its source before it verifies the license. When a state's upload would change a license that has an active privilege, the upload code decides whether to apply it now or wait; `record_license` always applies what it is given.
