# Eligibility Review Queue and Case View Implementation Plan

## Overview

Staff in a PA's state of qualifying license see the applications waiting on them, open one, ask the PA for more information, and record whether the PA is eligible. Nothing on the staff side exists yet: the statuses, events, and emails are built, but no route moves an application to `info_requested`, `eligible`, or `denied`, and the client has no staff application pages. On submission the Worker also looks the PA up with NCCPA and FSMB, and the case shows what each returned beside what the PA entered. The work ships as fourteen stacked pull requests on top of #302, above one small pull request that declares the state code path parameter once.

## Status (2026-12-14)

| Part | Branch | Pull request | State |
|---|---|---|---|
| The state code path parameter, declared once | `feature/SCRUM-117-state-code-in-path` | #319, on #302 | Open |
| Phase 1: the two lists | `feature/SCRUM-117-review-queue` | #320, on #319 | Open |
| Phase 2: the case | `feature/SCRUM-117-review-case` | #321, on #320 | Open |
| Phase 3: request information | `feature/SCRUM-117-request-information` | #322, on #321 | Open |
| Phase 4: the NCCPA lookup | `feature/SCRUM-117-nccpa-lookup` | #323, on #322 | Open |
| Phase 5: the FSMB lookup | `feature/SCRUM-117-fsmb-lookup` | #324, on #323 | Open |
| Phase 6: record a decision | `feature/SCRUM-117-record-decision` | #325, on #324 | Open |
| Phase 6b: the emails' wording (C7, C7n, C1) | `feature/SCRUM-117-decision-emails` | #326, on #325 | Open |
| Phase 7: the PA's record | `feature/SCRUM-117-practitioner-record` | #327, on #326 | Open |
| Phase 8: the queue page | `feature/SCRUM-117-queue-page` | #330, on #327 | Open |
| Phase 9a: the case page, read-only (license, requirements, personal information) | `feature/SCRUM-117-case-page` | #331, on #330 | Open |
| Phase 9b: the statements, the request thread, and NCCPA's and FSMB's results on the case | `feature/SCRUM-117-case-lookups-and-thread` | #332, on #331 | Open |
| Phase 12: ask for more information (built before 10 and 11, which wait on a decision) | `feature/SCRUM-117-request-page` | #334, on #332 | Open |
| Phase 13: the PA's record page | `feature/SCRUM-117-record-page` | #336, on #334 | Open |
| Phase 11: the review form | `feature/SCRUM-117-review-form` | #339, on #336 | Open |
| Phase 10: enter the license | `feature/SCRUM-117-license-entry` | #342, on #339 | Open |
| Phase 14: end to end, and docs | `feature/SCRUM-117-e2e-and-docs` | on #342 | Open |

Each new part branches from the one before it. The `e2e` check fails on all three for a test that already fails on #302 (`state-settings.spec.ts`, "The Commission adds a member state and makes it live"); it is left with #302.

What the first two parts settled for the rest:

- The staff routes are in `routes/application_review.py` and their queries in `repo/application_review.py`. The routes that change an application are in `routes/application_review_actions.py`, and Phase 6 adds its route there.
- Names, tests, and comments follow the `/csg-review` findings on Phase 1: a helper's name says what it does and to what, a test compares the whole response, a refusal asserts its body, and a function stays under 25 lines.
- `denial_reasons` on the case moved to Phase 6, with the form that uses it.

## Related

- **Spec**: L-05 in [`mvp-ticket-breakdown.md`](../../../../../product/backlog/mvp-ticket-breakdown.md); epic 7 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md)
- **Contract**: [SCRUM-114 plan](../api/2026-12-03-SCRUM-114-state-config-license-contract.md) §4, as amended by the decisions below
- **Designs**: Figma "PA Compact Parts Library", board block C. C3 `3538:36550`, C3e `4948:9430`, C4 `3539:36719`, C4nf `5068:102830`, C4e `4040:4373`, C4x `5068:104232`, C4a `5658:17832`, C4r2 `4944:9171`, C6r2 `4944:9522`, C4s `5068:103539`, C4s2 `5581:2`, C5 `3539:37050`, C5n `3828:4039`, C6 `3539:37448`, C6n `3828:4467`, C6b `3543:39221`, C6bn `5068:105140`; emails C1 `3538:36284`, C7 `3539:37602`, C7n `3828:4623`. Handoff notes: SCRUM-117 comments 12806, 12815, 12881, 12905
- **Flows**: [FLOW-02](../../../../../product/context/flows/02-sql-eligibility-verification.md) (review actions), [FLOW-06](../../../../../product/context/flows/06-state-machines.md) (application moves, unchanged), [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md) (events, unchanged)
- **Compact rules**: Rule 3 §3.4(a)(6) (other information the state asks for), §3.4(b) (the state evaluates, reviews the background check, and gives notice), §3.7(a)(1) (60 days), §3.9 (appeal to the denying state); Rule 4 §4.2(g) (no background check results), §4.3(c) (the state verifies and submits), §4.3(e)(4) (documents a state submits are kept), §4.6(a) (state access); ML §8.B.4 (no criminal history in a denial reason)
- **Evidence**: `SIGNAL-the-sql-is-the-sole-eligibility-authority`, `TENSION-04` (points 3 to 5), `ATOM-GOV-R3-01`, `-R3-02`, `-R3-04`, `-R3-05`, `-R4-01`, `-R5-01`, `-R5-04`, `-R5-08`
- Jira: SCRUM-117 (epic SCRUM-167). Blocked by SCRUM-114, SCRUM-115, SCRUM-116. Blocks SCRUM-118, SCRUM-122, SCRUM-129, SCRUM-155.
- Related tickets: SCRUM-155 (this plan builds its case-view half; its lookup on profile save and scheduled refresh stay there), SCRUM-153 (the stored result is decided here), SCRUM-227 (finding a PA's FSMB ID), SCRUM-31 (which source is the authority for each field)
- ADRs: [ADR-0022](../../../../adrs/0022-fsmb-client-and-mock.md), [ADR-0023](../../../../adrs/0023-nccpa-client-and-mock.md), [ADR-0009](../../../../adrs/0009-route-authorization-and-change-context.md), [ADR-0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md), [ADR-0006](../../../../adrs/0006-reference-time-zone-and-dates.md), [ADR-0013](../../../../adrs/0013-generated-api-client-and-mocks.md)
- **Area**: cross-cutting (api, client, e2e, docs)

## Decisions (agreed 2026-12-14)

1. **The frames win over the ticket text.** The queue shows Age, and Days left only on an Information requested row. The review is one tick, "I checked the license details and the requirements", plus the background-check date. No designation-basis check, no adverse-action panel, no bulk actions, no record correction (C4c2).
2. **The background-check date is not in the future and is saved only with the decision.**
3. **Eligible needs a license to make the record from.** The database constraint stays. The license of record is, in order: the state's own record, a license staff enter on the case, or the license FSMB reports for that state under the number the PA gave. With none of the three (C4nf), Eligible is refused and Not eligible is allowed. On a date mismatch (C4e), staff may still decide, and the value shown as the record is the verified one.
4. **Not eligible needs a reason.** A required "Reason" select appears when Not eligible is chosen. This departs from C4 and C5n, which draw none. The list is the active `eligibility` reasons without `eligibility_other`.
5. **A state may attach verification documents to its decision.** An optional upload in "Your review", several files, with the hint "Don't include background check results." Uploads stay pending on the page and attach when the decision is recorded, as the PA's files attach on submit. Removing one before deciding means not sending it. After the decision they are fixed. Only the state of qualifying license sees them.
6. **A request for information is a note.** The PA's reply returns the application to Submitted through the existing resubmit. No limit on rounds. A decision is refused while the application waits on the PA. The 60 days run from first submission.
7. **The thread is read from history.** The case lists each request and reply, newest first, from `participation_applications_history`. A file the PA attached is shown under the reply whose resubmission followed its upload.
8. **C6b is built here**, at `/practitioners/{id}`, reached from the success alert and the decided list. Its "PA records" breadcrumb is plain text until the list page exists (SCRUM-133). The "Rescind eligibility" button is left off (SCRUM-118).
9. **The decided list has no frame.** A table of Name, Date submitted, Decision, Date decided, at `/applications/decided`.
10. **The C4nf warning has no upload link.** It offers "ask {name} for more information" and a short form for staff to enter the license from their own system.
11. **NCCPA and FSMB are looked up when the PA submits or resubmits**, by the Worker, never while staff wait. A lookup that fails or finds nothing never blocks a decision; the case says what happened.
12. **FSMB's licenses are shown to compare, and become the license of record only on approval.** Nothing from FSMB is written to `qualifying_licenses` before staff record Eligible.
13. **Only licenses are shown from an FSMB report; both providers' full responses are kept.** Each lookup stores the response as received in `raw_response`, which no route returns. Board orders, DEA registrations, and the rest of a report are stored unread until the adverse-action work decides how they are used. Whether either provider permits keeping its responses is SCRUM-31's to settle before real data flows.
14. **NCCPA's answer is shown beside the PA's certification number**: status and dates, with a flag when the PA is not certified, NCCPA has no such PA, or NCCPA's last name differs from the PA's.
15. **The lookup is built before the roster question is settled.** FSMB answers a report only for a PA on the Commission's roster. Who adds PAs is open (SCRUM-31); this system stays read-only on FSMB (ADR-0022), and staff's own entry covers a PA FSMB has no report for.

Defaults taken without a separate decision:

- **Reading the list needs `read_general`; reading a case or a PA's record needs `read_private`**, because both show the date of birth and address. The matrix in `roles-and-permissions.md` says `read_general` for the case and is corrected. Every action needs `write`.
- **Reading a case or a record writes an audit entry**, as a staff document download does.
- **The license comparison is computed by the API**: the state's record is the license with the application's `sql_state_code` and the claimed number, compared after the same trimming and capitals `record_license` applies.
- **Recording Eligible links the license to the PA** with `record_license(..., practitioner_id=)`. For the state's own record it passes the record's own fields, so nothing but the link changes. For an FSMB license it passes FSMB's number and dates with `source='fsmb'`, status `active`, and `is_unrestricted=True`: FSMB's status is free text with no restriction flag, and the state's approval is what asserts both. A license already linked to another PA refuses the decision with `409 LINKED_TO_ANOTHER_PA`.
- **Each lookup is one row, never updated.** The case shows the latest per provider. A PA with no certification number gets no NCCPA call.
- **An FSMB ID is taken only when the search returns exactly one person**, as `get_fid_of_single_match` requires, and is saved on the practitioner.
- **Ages and days left come from the API**, in whole days in the reference time zone.

## Constitution Check

- **I**: one `states` router in `routes/application.py` and one in a new `routes/practitioner.py`; queries in `repo/`; errors as `AppError`; every route has `name` and `description`.
- **II**: the match column, age, days left, the allowed decisions, and every refusal are the API's. A case in another state is `404`.
- **III**: route tests against Postgres for every branch, including the other state's `403` on the path and `404` on the row.
- **V**: one Playwright spec for FLOW-02's staff side: eligible, not eligible, and request then reply, each page scanned for WCAG 2.1 AA.
- **VI**: each action is one transaction through `move_application_to_status`, which writes history and the event. The emails stay in the Worker's existing handlers, and the NCCPA and FSMB calls are two new handlers of `application.submitted` and `application.resubmitted`, so no request calls another service. No new event type. The verification stamps give each profile group its "verified by" provenance.
- **VII**: request models forbid unknown fields; the note is length-limited; document ids are checked for uploader, state, and a clean scan.
- **X**: USWDS parts only. The accordion on C3 is `Accordion` from `@trussworks/react-uswds`.
- **XIII**: age and days left use `days_between` and `get_resubmit_by_date`; "not in the future" uses `get_compact_today`.
- **XIV**: one additive migration (Phase 4): a new table, a nullable column, and a widened CHECK.
- **XV**: fourteen pull requests, each under 600 lines of production code.

## Current State Analysis

- `APPLICATION_TRANSITIONS` (`repo/participation_application.py:40-56`) already allows `submitted → info_requested | eligible | denied` and `info_requested → submitted | withdrawn`. `move_application_to_status` (`repo/application_transition.py:36`) is the only mover. Only the PA's submit, resubmit, and withdraw call it (`routes/application.py:361`, `:418`).
- The handlers `send_application_info_requested` and `send_application_decided` exist (`notifications/applications.py:74`, `:110`). The denial email reads the reason label with `.one()`.
- Database checks: an eligible application needs `qualifying_license_id`, `license_verified_at`, and `cbc_completed_on`; a denied one needs `denial_reason_code`; `idx_participation_applications_sql_queue (sql_state_code, status)` is the queue's index.
- A request is the history row that set `info_requested` (`information_request.py:31`); `resubmit_by` is derived from `opened_at`.
- `record_license` and `PUT /states/{st}/qualifying-licenses` exist (#301, #302). Nothing looks a license up from an application's claimed number, and nothing sets `<group>_verified_by_state` on a practitioner.
- `POST /states/{st}/documents` creates a state's pending upload (`routes/document.py:207`). `attach_document_to_owner` attaches once and never detaches. `documents_visible_to_state` already shows a state the documents of applications naming it.
- Client: `QueueList`, `CaseLayout`, `ConfirmModal`, `DataTable`, `DateFields`, `FilePickerField`, `ErrorSummary`, `HistoryTimeline`, `StatusTag`, `EmptyState`, and `AlertBanner` exist. `NAV_ITEMS_BY_PORTAL.state` already links `/applications` and `/practitioners` (`src/lib/navigation.ts`); neither page exists.
- `licensing_api/nccpa.py` and `licensing_api/fsmb.py` are complete clients that nothing calls. Only the Worker and jobs have their settings. `practitioners.fsmb_fid` does not exist. `chk_qualifying_licenses_source` allows `manual`, `upload`, `api`.
- No AWS environment reaches NCCPA (no credentials yet), and staging's FSMB secret is empty until FSMB issues demo credentials. There, both lookups record `failed`.
- Military affiliation is not collected or stored anywhere, so C4m and the "Military affiliation" row cannot be built here.

## Desired End State

A staff user with `write` in Kansas signs in, opens "Applications to review", opens a submitted application, and either sends a request (the PA is emailed, the row shows Information requested with its days left) or records a decision (the PA and the Commission are emailed, the queue shows the success alert, the PA's record shows the decision and its history). A user with only `read_private` sees the case without the review form. A user in another state gets `404`. `just lint`, `just test-coverage`, `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm test:coverage`, and the Playwright spec pass.

## What We're NOT Doing

- The 60-day withdrawal by staff, and withdrawing eligibility (SCRUM-118; frames C3w to C6wx, C6bw, C6bx).
- Compact Privilege applications. C3's second section renders its empty state only (epic 8).
- The "PA records" list and search (SCRUM-133), and uploading license records in bulk (epic 13).
- Military affiliation and its proof (C4m): follow-up ticket.
- Correcting the state's license record (C4c2), on hold behind SCRUM-31.
- Showing verification documents to the Commission or a remote state (Rule 4 §4.6(a), §4.2(d)): follow-up ticket.
- Any change to the PA's side of a request.
- Showing or acting on FSMB board orders, DEA registrations, education, or names; adding a PA to FSMB's roster or generating a report.
- The NCCPA lookup when a PA saves their profile, and the scheduled refresh (SCRUM-155).
- The AWS wiring for NCCPA, which waits for its credentials and sandbox URL (ADR-0023).

## Implementation Approach

API first, read before write, so each client part builds against a merged contract and generated types. Every API part regenerates `openapi.json` (`just openapi`) and the client schema (`pnpm generate`). Branches stack: `feature/SCRUM-117-review-queue` (part 1) on `feature/SCRUM-116-license-routes`, then one branch per part.

## Phase 1: API, the two lists

### Changes Required

**File**: `engineering/api/licensing_api/repo/application_review.py` (new)

- `is_received_by_state(state_code)`: the scope `sql_state_code == state_code` and `status != draft`.

**File**: `engineering/api/licensing_api/routes/application_review.py` (new; `routes/application.py` stays the PA's own routes)

`states = APIRouter(prefix='/applications')`, registered under `/states/{state_code}` in `routes/__init__.py`.

- `GET ''` and `GET '/decided'` (`read_general`): `Paged[ApplicationRowOut]`. Two routes, not a filter, because the lists are ordered differently. A row is `id`, `practitioner_id`, `full_name`, `opened_at`, `status`, `requested_at`, `resubmit_by`, `days_left`, `age_days`, `decided_at`. Undecided means `submitted` or `info_requested`, oldest first; decided means `eligible`, `denied`, `eligibility_withdrawn`, newest decision first.
### Success Criteria

#### Automated Verification

- [x] `cd engineering/api && just infra && just test-coverage`
- [x] `cd engineering/api && just lint`
- [x] `cd engineering/api && just openapi` leaves no diff after commit; `cd engineering/client && pnpm generate`

#### Manual Verification

- [ ] With the demo seed, the Kansas list returns the submitted application with its age.

---

## Phase 2: API, the case

Split from Phase 1, which came to about 670 lines of production code with it (Principle XV).

**File**: `engineering/api/licensing_api/repo/application_review.py`

- `find_license_on_record(session, state_code, claimed_number) -> QualifyingLicense | None`.
- `list_information_requests(session, application) -> list[InformationRequest]`: walks the history rows in order, pairing each `info_requested` row (note, `took_effect_at`) with the next `submitted` row (reply note, date) and the PA's documents created between them.
- `find_earlier_denial(session, application)`: the PA's latest denied application in the same state before this one, for C4a.

**File**: `engineering/api/licensing_api/routes/application_review.py`

- `GET '/{application_id}'` (`read_private`): `ApplicationCaseOut`, and an audit entry `participation_application.read`. It holds the row's fields plus:
  - `license`: `claimed_number`, `claimed_expires_on`, `on_record` (number, expiry, status, issue date, unrestricted, `source`, `as_of`) or null, `number_matches`, `expiry_matches`. Phase 5 adds `fsmb`.
  - `personal`: legal name, date of birth, correspondence email, residence address, other names, NCCPA number, program and year.
  - `attestations` with their text and accepted date, `sworn_name`, `sworn_at`.
  - `information_requests`, newest first.
  - `earlier_denial` (`decided_at`, `practitioner_id`) or null.
  - `may_review`: the caller holds `write` and the status is `submitted`.

### Success Criteria

#### Automated Verification

- [x] `just test-coverage`, `just lint`, `just openapi`, `pnpm generate`

#### Manual Verification

- [ ] With the demo seed, the case shows the license match and the PA's statements.

---

## Phase 3: API, request information

**File**: `engineering/api/licensing_api/routes/application_review_actions.py` (new; `application_review.py` stays the routes that read)

`POST '/{application_id}/information-requests'` (`write`, 201). Body `InformationRequestCreate`: `note` (1 to 4000 characters, trimmed). Locks the row, calls `move_application_to_status(..., INFO_REQUESTED, EventType.APPLICATION_INFO_REQUESTED, request_note=note)`, commits, returns the list's row. A status other than `submitted` is `409 INVALID_TRANSITION`.

It returns the row, not the case: `write` does not include `read_private`, and the case shows the PA's private fields.

### Success Criteria

#### Automated Verification

- [x] `just test-coverage`, `just lint`, `just openapi`
- [x] Tests: the history row holds the note, the event is emitted, the PA's `/me` application shows the note and `resubmit_by`, a second request while waiting returns 409, a read-only user returns 403, another state returns 404, and after the PA resubmits the thread holds the request and the reply.

---

## Phase 4: API, the NCCPA lookup

**File**: `engineering/api/db-migrations/20261215_090000_credential_lookups.sql`

- `credential_lookups`: `id`, `practitioner_id`, `application_id`, `event_id` (unique with `provider`, so a replayed event stores one row), `provider` (`nccpa`, `fsmb`), `outcome` (`found`, `no_match`, `several_matches`, `no_report`, `failed`), `fetched_at`, `result` (JSONB: the fields the case shows), `raw_response` (JSONB: the provider's answer as received, NULL when there was none), audit columns; indexes on both foreign keys. No `public_id`: no route addresses a lookup. A trigger refuses updates and deletes, and there is no history table.
- `practitioners.fsmb_fid CHAR(9)`, nullable.
- `chk_qualifying_licenses_source` widened to include `fsmb`.

**Files**: `engineering/api/licensing_api/repo/credential_lookup.py` (model, `record_lookup`, `find_lookup_for_event`, `find_latest_lookup`), `engineering/api/licensing_api/credential_checks.py` (`credential_check_handlers(nccpa)`, to which Phase 5 adds the FSMB client and handler), `handlers.py`, `worker.py` (one client per process).

`look_up_nccpa_certification`, a handler of `APPLICATION_SUBMITTED` and `APPLICATION_RESUBMITTED`: with a certification number, calls `get_certification_status` and stores `certification_status`, `certification_date`, `expiration_date`, and NCCPA's name; `None`, or a number that is not an NCCPA ID, is `no_match`; `NccpaError` is `failed` and is logged, not raised, so the event is not retried forever. Each lookup writes an audit entry `credential_lookup.performed`.

The case response gains `certification`, null until NCCPA has been asked: the latest lookup's `outcome`, `fetched_at`, `status`, `certified_on`, `expires_on`, and `last_name_differs` (decision 14). The PA's number stays in `personal`. Not certified and no such PA are read from `status` and `outcome`.

### Success Criteria

#### Automated Verification

- [x] `just test-coverage`, `just lint`, `just openapi`
- [x] Tests against `nccpa-mock`: a certified PA, a lapsed PA, an unknown PA, a PA with no number (no call), a provider error (`failed`, the handler still succeeds), a replayed event (one row), a name that differs, and that `raw_response` holds NCCPA's answer as received.

---

## Phase 5: API, the FSMB lookup

**File**: `engineering/api/licensing_api/credential_checks.py`

`look_up_fsmb_licenses`, a handler of the same two events: uses the saved `fsmb_fid`, or searches by legal name and date of birth and saves the ID when exactly one person matches (`no_match` or `several_matches` otherwise); reads the current report (`None` and `REPORT_NOT_READY` are `no_report`); stores each license's issuer, type, status, number, issue date, expiration date, and report date, with the report's `as_of`, in `result`, and the whole report in `raw_response`. `FsmbError` is `failed`.

The case response's `license` gains `fsmb`, null until FSMB has been asked: the lookup's `outcome`, `fetched_at`, and `as_of`, and the licenses whose issuer is the application's state, each with `number_matches` and `expiry_matches`. `issuer_name` may be a code or a state's name (`docs/fsmb.md`), so both are compared.

### Success Criteria

#### Automated Verification

- [x] `just test-coverage`, `just lint`, `just openapi`
- [x] Tests against `fsmb-mock`: one match with a license in the state, a license only in another state, no match, several matches, a member with no report, a provider error, a replayed event, that no board order reaches `credential_lookups.result`, and that the case response carries nothing from `raw_response`.

---

## Phase 6: API, record a decision

**File**: `engineering/api/licensing_api/repo/application_review.py`

`record_eligibility_decision(session, ctx, application, decision)` in the caller's transaction:

- **Eligible**: takes the state's license on record, or else the FSMB license in that state whose number is the PA's (neither: raises `LicenseNotOnRecordError`); records and links it with `record_license(..., practitioner_id=)` as the defaults above say (conflict: raises `LicenseLinkedElsewhereError`); stamps `verified_by`/`verified_at` on the license and `<group>_verified_by_state`/`_verified_at` on the PA's five groups, each with its own history row [Rule 4 §4.3(c)]; sets the PA's `current_sql_state_code`; moves the application to `ELIGIBLE` with `qualifying_license_id`, `license_verified_at/by`, `cbc_completed_on`, `decided_at/by`.
- **Not eligible**: moves it to `DENIED` with `cbc_completed_on`, `denial_reason_code`, `decided_at/by`. `license_verified_at/by` is set, since the tick is required either way.
- Both attach the state's documents with `attach_document_to_owner`.

**File**: `engineering/api/licensing_api/routes/application.py`

The case response gains `denial_reasons` (code, label): the active `eligibility` reasons without `eligibility_other`, for the form's select.

`POST '/{application_id}/decision'` (`write`). Body `EligibilityDecisionCreate`:

```python
decision: Literal['eligible', 'not_eligible']
background_check_completed_on: date
checked_license_and_requirements: Literal[True]
denial_reason_code: str | None = None
document_ids: list[UUID] = Field(default_factory=list, max_length=20)
```

Refusals: a date after `get_compact_today` (422); `not_eligible` without an active `eligibility` reason other than `eligibility_other`, or `eligible` with one (422); a document that is not this caller's unattached clean upload in this state (404, or `409 DOCUMENT_NOT_CLEAN`); a status other than `submitted` (`409 INVALID_TRANSITION`); no license on record (`409 LICENSE_NOT_ON_RECORD`, new `ErrorCode`); linked elsewhere (`409 LINKED_TO_ANOTHER_PA`). A refusal rolls back before raising.

**Phase 6b, its own pull request** — `engineering/api/licensing_api/notifications/templates/application_eligible.*`, `application_denied.*`, `application_submitted_state.*`: wording from C7, C7n, C1. C1 gains the PA's name, the date, and a link to the case.

As built: the service is `repo/eligibility_decision.py` and the route is in `routes/application_review_actions.py`, returning the list's row as Phase 3 does. The case also gains `may_find_eligible`. The PA's own application and document routes leave out a document a state uploaded.

### Success Criteria

#### Automated Verification

- [x] `just test-coverage`, `just lint`, `just openapi`
- [x] Tests: each refusal above; eligible from the state's record, from a license staff entered, and from an FSMB license (`source` is `fsmb`); no `qualifying_licenses` row exists from FSMB before the decision; eligible stamps the license, the five groups, and the PA's state, and emits `application.eligible`; not eligible stores the reason and emits `application.denied`; documents are attached and visible to Kansas staff and not to Oklahoma's; a second decision returns 409; a decision while `info_requested` returns 409; today's date is accepted and tomorrow's refused with time frozen.

#### Manual Verification

- [ ] maildev shows the PA's and the Commission's emails with the frames' words.

---

## Phase 7: API, the decided list's record

**File**: `engineering/api/licensing_api/routes/practitioner.py` (new, `states = APIRouter(prefix='/practitioners')`)

`GET '/{practitioner_id}'` (`read_private`, scope `related_to(state_code)`): `PractitionerRecordOut`, with an audit entry `practitioner.read`. It holds the PA's state of qualifying license and decision summary (license number and expiry, verified by and when, background check date, or the not-eligible reason), personal information, the latest application's attestations, the verification documents when the caller's state is the state of qualifying license, and `history`: rows of `at`, `what` (a `RecordEventKind`), `by` (the user's name, or "PA Compact" for the system user), newest first. History is read from the application's and practitioner's history rows and from `notifications` sent to the PA for the application's events.

### Success Criteria

#### Automated Verification

- [x] `just test-coverage`, `just lint`, `just openapi`
- [x] Tests: the history after an eligible decision equals C6b's five rows in order; a PA unrelated to the state returns 404; a remote state related by a privilege request sees no verification documents.

---

## Phase 8: Client, the queue

**Files**: `engineering/client/src/app/applications/page.tsx`, `src/lib/applicationReview.ts`, `src/i18n/en/review.json`, stories and tests.

C3, C3e, C6r2: two sections, the eligibility table through `QueueList` (Name, Date submitted, Status, Days left when any row waits on the PA, Age), the "How reviewing works" `Accordion`, the Compact Privilege section's empty state, and "View decided applications". `/applications/decided` is the decided table (decision 9).

As built: the success alert (C6, C6n, C6r2) is not here. It is added with the page that sets it, Phase 11 for a decision and Phase 12 for a request. `src/lib/remembered.ts` is an uncommitted file from other work, so the alert needs its own small store. The lists load up to 100 rows and say so when a state has more.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit && pnpm test:coverage && pnpm build` (locally the build and the coverage total fail only on the untracked `Receipt.tsx`)

#### Manual Verification

- [ ] The page matches C3 and C3e at desktop and mobile widths.

---

## Phase 9: Client, the case, read-only

**Files**: `src/app/applications/case/page.tsx` (the id is a query parameter, since the client is a static export), `src/components/LicenseComparisonTable.tsx`, `src/components/InformationRequestThread.tsx`, stories and tests.

C4 through `CaseLayout`: breadcrumb, name, status and date, the comparison table with its Match column and where the record came from, FSMB's licenses beside it when there is no state record or they differ, NCCPA's status under "Holds a current NCCPA certification" with its flag, a line saying so when a lookup failed or found nothing, the requirements list, personal information, attestations. Variants by data: the C4nf and C4e warnings, the C4a notice, the C4s thread. A user without `may_review` sees no review section.

### Success Criteria

- [x] Automated: as Phase 8.
- [ ] Manual: each variant matches its frame using the seed's applications. Seen in a browser: C4 and C4s (an application waiting on the PA). The seed has no application without a license on record, with a differing date, or with an earlier denial, so C4nf, C4e, and C4a are covered by tests only.

As built: split in two, because the whole page came to 906 lines (Principle XV). The sections are in `src/app/applications/case/` (`CaseNotices.tsx`, `LicenseDetails.tsx`, `CaseSections.tsx`). The C4nf warning drops "as of {date}", which a state with no record cannot give. The words for NCCPA's and FSMB's results have no frame (SCRUM-248).

---

## Phase 10: Client, enter the license

**Files**: `src/app/applications/case/LicenseEntryForm.tsx`, stories and tests.

On C4nf, under the warning: license number (filled with the PA's), status, issue date, expiration date, and "full and unrestricted", saved with `PUT /states/{st}/qualifying-licenses`. The case reloads with the state's record in the table. `409 LINKED_TO_ANOTHER_PA` shows as a form error.

### Success Criteria

- [x] Automated: as Phase 8.
- [ ] Manual: after saving, Eligible is enabled and the table's record column says the state entered it. Not seen in a browser: the demo seed has no application without a license on record. Covered by tests.

As built: the form is a section under the warning, with a required "Status as of" date. Saving loads the application again, so the comparison shows the state's new record and Eligible becomes available.

---

## Phase 11: Client, the review form

**Files**: `src/app/applications/case/ReviewForm.tsx`, stories and tests.

`react-hook-form` with `DateFields`, the tick, the Eligible and Not eligible radios, the Reason select shown for Not eligible, `FilePickerField` for the state's documents (uploaded through `POST /states/{st}/documents`, listed with a Remove button, held in page state), `ErrorSummary` with C4x's words, and `ConfirmModal` with C5's or C5n's words. Eligible is disabled with the reason beside it when there is no state record, no license staff entered, and no matching FSMB license. On success it stores the alert and goes to the queue. API refusals map to field errors.

### Success Criteria

- [x] Automated: as Phase 8.
- [ ] Manual: C4x, C5, C5n, and C6 match; a removed file is not attached after the decision. Seen in a browser: the form (C4), the errors (C4x), the confirmation (C5), an eligible decision recorded, and the notice (C6). Not eligible and the upload are covered by tests.

As built: the future-date refusal comes from the API, since the client does not know today's date in the reference time zone. C5n's dialog words were not readable from the frame and follow C5's and C6n's. Until Phase 10 exists, an application with no license to link has Eligible disabled with a line saying why.

---

## Phase 12: Client, ask for more information

**Files**: `src/app/applications/case/request/page.tsx`, tests.

C4r2: the case above a required note with the frame's hint and the resubmit date from the API, "Send request", and Cancel. On success, the C6r2 alert on the queue.

### Success Criteria

- [x] Automated: as Phase 8.
- [ ] Manual: after the PA replies in another session, the case shows the thread as C4s. Seen in a browser: the form (C4r2), sending a request, and the notice on the list (C6r2).

As built: the case gains `answer_by_if_asked`, because the form's hint names the day before any request exists. The notice is kept in the tab's session storage by `src/lib/reviewNotice.ts`. `CaseView.tsx` and `useApplicationCase.ts` are shared by the case page and this one.

**Settled for Phase 10 (2026-12-14)**: `PUT /states/{st}/qualifying-licenses` requires `status_effective_on`, so the form gains a required "Status as of" date.

---

## Phase 13: Client, the PA's record

**Files**: `src/app/practitioners/record/page.tsx`, tests.

C6b and C6bn: the summary box, eligibility, personal information, attestations, the state's documents, "Compact Privileges: None yet.", and the History table through `DataTable`. No "Rescind eligibility" button.

### Success Criteria

- [x] Automated: as Phase 8.
- [ ] Manual: reached from the success alert and the decided list; matches C6b and C6bn. Seen in a browser: C6b, reached from the decided list. C6bn's history rows match what Phase 7 assumed.

As built: `src/lib/useRecordFromAddress.ts` loads the record named in the address for the case page, the request page, and this one. The not-eligible summary adds the reason, which C6bn predates. The summary box also words the statuses C6b and C6bn do not draw (under review, waiting on the PA, withdrawn).

---

## Phase 14: End to end, and docs

**Files**: `engineering/e2e/tests/eligibility-review.spec.ts`; `engineering/docs/eligibility-review.md` (new); `engineering/docs/roles-and-permissions.md`; `engineering/docs/documents.md`; `engineering/docs/notifications.md`; `engineering/docs/fsmb.md`, `nccpa.md`, `qualifying-licenses.md`, `data-model.md`, `architecture.md`; `product/context/flows/02-sql-eligibility-verification.md`.

- **As built (agreed 2026-12-14)**: one spec for the state's acceptance flow, on a demo PA seeded for it alone (Rae Review): the list, the application, the missing-items errors, an eligible decision from the state's own record, the notice, the PA's record, and the decided list. A second test shows another state's staff cannot open a Kansas application. The journeys below that need the Worker (an FSMB license) or change other demo PAs (not eligible, request and reply) are left to the unit and route tests.
- Planned Playwright journeys: staff find an application eligible from an FSMB license; staff enter a license FSMB has no report for, then approve; staff find one not eligible; staff ask for more, the PA replies, staff decide; a state user in another state cannot open the case.
- FLOW-02's review-actions table is brought in line with the decisions above: verify, background-check date, and documents happen with the decision.

### Success Criteria

- [ ] `cd engineering/e2e && pnpm test`
- [ ] `pre-commit run --files <changed files>`
- [ ] `cd engineering/api && just test-coverage` (the docs tests read the permission matrix)

## Testing Strategy

- **API**: through the endpoints against Postgres, with `make_user(role='state_staff', state_code='KS', permissions={'KS': [...]})` and `make_application`. Every `and` and `or` in the refusals is exercised on both sides. Whole payloads are compared.
- **Client**: Testing Library with the generated mocks; one test per variant and per refusal.
- **E2E**: the journeys in Phase 14.

## Security Impact Assessment

- **Data**: the PA's private fields (date of birth, address, email, NCCPA number), the attestations, the state's note and the PA's reply, the PA's and the state's documents. Tier: States and Commission.
- **Flow**: read by staff of the state of qualifying license only; another state gets `404`. Case and record reads are audit-logged; changes are in history.
- **Background check results** must never enter the system (Rule 4 §4.2(g)). The API stores a date only. A free-text note and a file upload can carry them, so both fields carry the hint "Don't include background check results", and the denial reasons are a fixed list.
- **The note is never emailed.** The existing handler sends a link only.
- **A wrong link** would open a PA's record to a state. Eligible links only the license whose number the PA gave in the state they named, and refuses one linked to another PA.
- **Outbound to FSMB**: the PA's legal name and date of birth, to the party that holds the same person's record; the data-sharing agreement has to cover it before any environment uses real data. NCCPA receives only the PA's NCCPA ID, never an SSN.
- **Stored from the lookups**: the fields the case shows (NCCPA's status, dates, and name; FSMB's license fields), and each provider's full response in `raw_response`. A raw FSMB report holds board orders with free-text comments and DEA numbers and locations: confidential disciplinary data, in the States and Commission tier. No route returns `raw_response`, a test asserts it, and it is never logged or copied into a history table. The FSMB ID is private-tier.
- **Permission to keep the responses** is not confirmed for either provider (SCRUM-31; the FSMB NDA was not complete on 2026-11-13). It must be before any environment reads real data.
- **A wrong FSMB match** would show another person's licenses. The ID is taken only on exactly one match, and FSMB's licenses are never written as the record without staff's approval.
- **Documents**: only the caller's own clean, unattached uploads in that state attach; a remote state does not see them.

## Dates and Deadlines

- `age_days = days_between(compact_date_at(opened_at), today)`.
- `days_left = days_between(today, get_resubmit_by_date(opened_at))`, only while `info_requested`.
- `background_check_completed_on <= get_compact_today`.
- Tests freeze time on the submission day, day 59, day 60, and day 61, and across a daylight-saving change.

## Migration Notes

One migration in Phase 4, compatible with the running release: a new table nothing else reads, a nullable column, and a CHECK that only widens. `qualifying_licenses` is small, so re-adding its CHECK does not hold a lock for long.

## Documentation Updates

`eligibility-review.md` (what staff can do, permissions, events, refusals, and what each lookup shows), `fsmb.md` and `nccpa.md` (what now calls each client and what is stored), `qualifying-licenses.md` (the `fsmb` source), `data-model.md` (`credential_lookups`, `fsmb_fid`), the architecture diagram's Worker calls, the permission matrix rows for `/states/{st}/applications` and `/states/{st}/practitioners/{id}`, who may see a state's verification document, the C1 email's new fields, and docstrings and JSDoc on everything new.

## Performance Considerations

The queue reads through `idx_participation_applications_sql_queue` and is paged. The thread reads one application's history, a handful of rows.

## Follow-ups (Jira, linked to SCRUM-117)

- SCRUM-246: collect and show military affiliation and its proof (C4m).
- SCRUM-247: let the Commission and a remote state where the PA holds a privilege see a state's verification documents.
- SCRUM-248: ask Moe to draw the Reason select, the document upload, the decided list, the license entry form, and the NCCPA and FSMB results on the case.
- SCRUM-249: confirm with FSMB and NCCPA that their responses may be kept, and for how long, and decide who adds PAs to the Commission's FSMB roster (for SCRUM-31).
- SCRUM-250: show FSMB board orders on the case, with the adverse-action work.

## References

- Similar implementation: `engineering/api/licensing_api/routes/qualifying_license.py`, `routes/state_settings.py`; `engineering/client/src/app/settings/state/page.tsx`
