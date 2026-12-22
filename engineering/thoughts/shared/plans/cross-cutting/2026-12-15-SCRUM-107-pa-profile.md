# The PA profile and uniform data set (SCRUM-107) Implementation Plan

## Overview

Finish the PA's profile. Part 1 (PR #210) let a PA save their date of
birth, address, NCCPA number, and other names. This plan adds the rest
of the uniform data set the PA enters, a code-verified change of the PA's
email address (which is also their sign-in), history of profile changes
on the staff view of a PA's record, and the profile pages for PAs (PR1,
PR2, PR3, PR3b) and staff (SP1), with a password change on both.

## Related

- **Spec**: epic 5 in `product/backlog/mvp-jira-tickets.md` (line 185),
  U-03 in `product/backlog/mvp-ticket-breakdown.md` (lines 335–340); the
  frames PR1, PR2, PR3, PR3b, and SP1 in the accounts handoff note on
  SCRUM-106 (comment 12802) and Moe's changes on SCRUM-107 (comments
  12882, 12887)
- **Flows**: [FLOW-01](../../../../../product/context/flows/01-end-to-end-privilege-issuance.md)
  (phase 0, the profile), [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md)
  (`practitioner.profile_changed`, `practitioner.email_change_requested`)
- **Compact rules**: Rule 4 §4.3(c)(1)–(10) (the fields), Rule 4
  §4.3(e)(1)–(2) (address and email change history), Rule 3 §3.4(a)(3)
  (service of process by mail; report an address change within 30 days)
- **Decisions**: Q-10 (PA edits, history records it, no email to the
  SQL); Q-11 (SSN, split out); question log 38 (changes to verified
  details go to the state of qualifying license); Slack 2026-11-16
  (after verification a PA edits only their address and contact details)
- Jira: SCRUM-107. Related: SCRUM-204 (the stamp on a field the PA
  fills in, not here), SCRUM-208 (practitioner row at first sign-in,
  already done by `context.py:_first_sign_in`; close it)
- ADRs: 0005 (data model), 0007 (SSN, not built here), 0009 (change
  context), 0012 (outbox), 0014 (email templates), 0029 (PA user pool)
- **Area**: cross-cutting (api, client, e2e)

## Decisions taken while planning

- **The email change changes the sign-in email.** Confirming the code
  sets both `users.email` and `practitioners.correspondence_email`. The
  PA pool signs in by email (`username_attributes = ["email"]`,
  `cognito.tf:154`), so confirm also sets the new email on the Cognito
  user, before it commits. No ADR: the reasoning is here and in
  `engineering/docs/`.
- **Confirm calls Cognito itself, not through the Worker.** If Cognito
  refuses the address, confirm returns `409 USER_EXISTS` and saves
  nothing, so the database never says one address while Cognito signs
  the PA in with another. The reverse (Cognito changes, the commit
  fails) leaves the PA signing in with the new address; sign-in finds
  them by `sub` (`context.py:65`), and confirming again succeeds,
  because the Cognito update is safe to repeat. Raised in review of PR
  #346.
- **Cognito is addressed by the user's `sub`, not their email.** The
  Cognito call passes `users.public_id` as `Username`, which never
  changes, so it does not depend on the old address. Cognito accepts
  `sub` as the username in a pool that signs in by email.
- **The API issues the code, not Cognito.** Cognito's attribute codes
  last 24 hours and come from Cognito's sender; the spec asks for 15
  minutes, a notice to the old address, and our templates.
- **SSN is a separate ticket**, SCRUM-253 (ADR-0007's encryption is
  not built).
- **Sex is not collected.** The Commission decided on 2026-12-16 that
  the system does not need to collect gender (Nebi's comment 13165 on
  SCRUM-107), so SCRUM-254 closed without being built.
- **Password change happens in the browser** through Cognito's
  `changePassword`, for PAs and staff. No API change.
- **What a PA may change after verification**: the residence and
  contact groups (address, phone, email) and the NPI, which is never
  verified. The identity, education, and certification groups are
  fixed once verified (`409 VERIFIED_BY_STATE`), as part 1 does for
  date of birth, other names, and NCCPA number.
- **No email to states on a profile change** (PR2e is after MVP).
  `practitioner.profile_changed` keeps no handler.

## Constitution Check

- **I.** New routes in `routes/profile.py` and a new
  `routes/email_change.py`; queries in `repo/`; errors as `AppError`. No
  new dependency: the code uses `secrets` and `hmac` from the standard
  library.
- **II.** Every lock and check is in the API; the client hides "Change"
  on verified rows only as a convenience. A PA reaches only their own
  record through `get_own_practitioner`.
- **III.** Every endpoint tested through the API against Postgres;
  Cognito mocked at the `IdentityProvider` boundary in handler tests.
  100% branch coverage on both components.
- **IV.** The API calls the same Cognito client against Floci
  locally. Phase 2 starts by confirming Floci supports
  `AdminUpdateUserAttributes` with `sub` as the username; phase 5
  confirms `ChangePassword`. If
  either is missing, the gap is fixed in `engineering/mocks/cognito`,
  not with a switch in the app.
- **V.** Phase 7 adds Playwright tests for the profile, address change,
  email change, password change, and staff profile, each with an error
  path and an accessibility scan.
- **VI.** Each write is one transaction with history and an event. The
  one exception is a wrong code: confirm commits the added failed
  attempt (and the cancel on the fifth) before it returns `422`, or
  the error would roll the count back and the limit would never apply.
  The code email is sent by the Worker. No hard deletes: a used or
  expired request row is kept with `confirmed_at` or `cancelled_at`.
- **VII.** The request row stores only the code's hash. The code is
  single-use, expires after 15 minutes, and allows 5 tries. The code
  email's queued row holds the code in its `context` until the email
  is sent or fails for good; the sender then removes it. The hash is
  not keyed, so whoever can read the database can recover a code by
  trying all million; the 15 minutes and the PA's session are what
  protect it. Request bodies forbid unknown fields.
- **VIII.** Log the email-change request, confirmation, and failure
  (no addresses, no code), and the Cognito call's duration and outcome
  (already in `IdentityProvider._call_cognito`).
- **IX.** Rule citations at the point each rule is encoded (lock
  constants, history reads, the copy about service of process).
- **X.** USWDS components through the existing form components; new
  strings in a new `profile` i18n namespace; a story for every new
  page and component.
- **XI.** Update `engineering/docs/data-model.md`,
  `notifications.md`, `roles-and-permissions.md`, and a new
  `engineering/docs/profile.md`.
- **XIII.** The 15-minute window is an instant, compared in UTC
  (`utc_now()`); no calendar days are involved. Graduation year is an
  integer. NCCPA expiry is a `DATE`.
- **XIV.** One additive migration (a new table). See Migration Notes.
- **XV.** Seven stacked PRs, each under 600 lines of production code.

## Current State Analysis

- `routes/profile.py`: `GET`/`PATCH /me/profile` for `date_of_birth`,
  `residence`, `nccpa_certification_number`, `other_names`. Fields are
  grouped in `_PROFILE_FIELDS_BY_GROUP` (38) and locked in
  `_FIELDS_FIXED_ONCE_VERIFIED_BY_GROUP` (54). Each change writes
  history, sets `<group>_entered_by`, and emits
  `practitioner.profile_changed` (202–204).
- Nothing sets `legal_*`, `phone`, `correspondence_email`, `npi`,
  `pa_program_*`, or `nccpa_certification_status`/`_expires_on`.
  Registration (`practitioners.register_practitioner`) creates an empty
  record, so a real PA's legal name is never recorded.
- `EventType.PRACTITIONER_EMAIL_CHANGE_REQUESTED` exists
  (`repo/domain_event.py:26`) but is never emitted.
  `tests/test_event_catalogue.py:15-25` lists it and `profile_changed`
  as having no handler.
- `IdentityProvider` (`identity.py`) has `invite_user` and
  `remove_authenticator`; no attribute update. `accounts.py` holds the
  Worker handlers that call it; the API has no `IdentityProvider` of
  its own. The API, Worker, and jobs share one task role
  (`cognito.tf:232`), which has no `AdminUpdateUserAttributes`.
- `get_db_session` (`dependencies.py:14`) does not commit: a route
  commits, and anything uncommitted is dropped when the route raises.
- `queue_notification` saves its `context` on the `notifications` row,
  and the sender (`notifications/sender.py`) never clears it. The
  `notifications` table has no history table.
- The staff record (`GET /states/{st}/practitioners/{id}`,
  `routes/practitioner.py:151`) builds history from applications and
  sent emails only (`repo/practitioner_record.py:118`), and
  `PersonalInformationOut` carries no verification stamps.
- Client: no profile page; `/me/profile` is used only by the
  application's first step. `lib/navigation.ts` has no profile item;
  the name in `AppShell.tsx:124` is plain text. `lib/auth.ts` has no
  password change.

## Desired End State

- A PA enters every field in Rule 4 §4.3(c)(1)–(10) except sex and SSN.
  Verified identity, education, and certification fields cannot be
  changed by the PA; address, phone, and email can, and the state's
  stamp stays.
- A PA changes their email by entering a code sent to the new address
  within 15 minutes; the old address is told. After confirming, the PA
  signs in with the new address.
- Every address and email change is a history row and appears, with
  its date, on the staff view of the PA's record beside the state's
  verification stamp.
- PAs see "Your profile" (PR1) with PR2, PR3/PR3b, and a password
  change; staff see SP1 with a password change. "Your profile" is the
  last menu item and the signed-in name links to it.

### Key Discoveries

- The lock compares only fields the body sets, and allows filling an
  empty field (`profile.py:221-243`). New locked fields join the same
  constant.
- `history.write_history` diffs snapshots; `practitioners_history`
  already records every column change, so address and email history
  need no new table (`data-model.md:173`).
- Handlers run in a savepoint as the system user and are idempotent on
  `(event_id, handler)` (ADR-0012); `queue_notification` is idempotent
  on `event:template:address`.
- The API finds a user by token `sub` (`context.py`), so a session
  outlives the email change.
- `nccpa.CertificationStatus` already lists NCCPA's status values.

## What We're NOT Doing

- SSN (follow-up ticket), and sex (not collected, by Commission decision).
- SCRUM-204's change to stamps on filled-in fields.
- Emailing states about a profile change (PR2e, after MVP), and any
  handler for `practitioner.profile_changed`.
- A "re-verification needed" flag (trimmed in the breakdown).
- Changing a staff member's name or email (SP1 says whom to ask).
- Changing the state of qualifying license (a new application).
- Self-service recovery of a lost sign-in code.

## Implementation Approach

API first, one capability per PR, then the client pages against the
regenerated schema, then end-to-end tests. Each phase is a PR stacked on
the one before.

## Phase 1: The rest of the PA-entered fields

### Overview

Extend `PATCH /me/profile` and `ProfileOut` with the remaining fields.

### Changes Required

#### 1. Profile route

**File**: `engineering/api/licensing_api/routes/profile.py`

- `ProfileUpdate` and `ProfileOut` gain: `legal_first_name`,
  `legal_middle_name`, `legal_last_name`, `name_suffix`, `phone`,
  `npi`, `pa_program_name`, `pa_program_graduation_year`,
  `nccpa_certification_status` (`nccpa.CertificationStatus`),
  `nccpa_certification_expires_on`. `ProfileOut` also gains
  `email` (`correspondence_email or users.email`).
- Validation: `phone` as US digits (10, after stripping punctuation),
  `npi` 10 digits, graduation year 1950–2100 (as the column's CHECK),
  `legal_last_name` required once set (a PATCH cannot clear it).
- `_PROFILE_FIELDS_BY_GROUP` adds the legal names to `identity`,
  `phone` to `contact`, `pa_program_*` to `education`, and the NCCPA
  status and expiry to `certification`. `npi` belongs to no group.
- `_FIELDS_FIXED_ONCE_VERIFIED_BY_GROUP` adds the legal names to
  `identity`, both education fields under a new `education` key, and
  the NCCPA status and expiry to `certification`. `residence` and
  `contact` stay editable, citing Rule 4 §4.3(e)(1)–(2).
- `ProfileOut.verified` also lists the residence and contact fields
  when their groups are verified, so the client can show the stamp
  beside them. The 409 check reads the fixed-field constant, not
  `verified`, so they stay editable.
- `GET` docstring no longer says the legal names come from
  registration.

#### 2. Application wizard

No change in this phase; the new fields are optional. The wizard's use
of them belongs to the application work, not here.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/api && just infra`
- [x] `cd engineering/api && just test-coverage`
- [x] `cd engineering/api && just lint`
- [x] OpenAPI document regenerated; `cd engineering/client && pnpm generate && pnpm exec tsc --noEmit`

#### Manual Verification

- [x] With `just dev`, a PATCH of each new field returns it, and a PATCH
  of a verified legal name returns `409 VERIFIED_BY_STATE`

**Implementation Note**: pause for manual confirmation before the next
phase.

---

## Phase 2: Change the email address with a code

### Overview

A PA asks to change their email, gets a 15-minute code at the new
address, and confirms it. The Worker sends the code and the notice;
confirm updates Cognito itself, before it commits.

### Changes Required

#### 0. Check Floci first

Done: Floci changes the email with `admin_update_user_attributes` and
the user's `sub` as `Username`; the new email signs in, the old one does
not, a repeat succeeds, and an address another account has answers
`AliasExistsException`. No mock change needed.

#### 1. Migration

**File**: `engineering/api/db-migrations/20261216_090000_email_change_requests.sql`

`email_change_requests`: `public_id`, `user_id`, `new_email`, `code_hash`, `code_expires_at`, `failed_attempts`,
`confirmed_at`, `cancelled_at`, and the audit columns, with
`add_audit_columns_trigger`.

*Changed while building*: no history table. The row is working state,
like `notifications`; the change it leads to is in
`practitioners_history`, and the change to `users.email` (a table with
no history) is a `user.email_changed` audit entry. Writing history for
each failed attempt would also have needed an event for each.

#### 2. Repo

**File**: `engineering/api/licensing_api/repo/email_change.py`

`EmailChangeRequest` model with `is_open`; `lock_open_request(session,
user_id)`, `count_requests_since(session, user_id, since)`.

#### 3. Code helpers

**File**: `engineering/api/licensing_api/email_change.py`

- `generate_code()`: six digits from `secrets.randbelow`.
- `hash_code(code, request_public_id)`: SHA-256 of the request's ID and
  the code; `code_matches` compares in constant time.
- `CODE_LIFETIME = timedelta(minutes=15)`, `MAX_FAILED_ATTEMPTS = 5`,
  `MAX_REQUESTS_PER_HOUR = 5`.

*Changed while building*: no `EMAIL_CHANGE_CODE_KEY`. An unkeyed hash
of a six-digit code can be reversed by trying every code, so a database
reader can recover a live code, as they can from the queued email until
it is sent. A key would close that gap only for the code's 15 minutes,
which still need the PA's session, at the cost of a secret in both the
API and the Worker. Agreed in review of PR #346.

#### 4. Routes

**File**: `engineering/api/licensing_api/routes/email_change.py`,
mounted under `/me` with `MANAGE_OWN_RECORD`.

- `POST /me/email-change` `{email}` → `202`, `Data[EmailChangeOut]`
  (`{new_email, requested_at}`). Lowercases the address; `422` if it
  equals the current one; `429 RATE_LIMITED` over 5 requests in an
  hour. Cancels any open request, inserts a new one, writes history,
  emits `practitioner.email_change_requested`. It never says whether
  the address has an account.
- `POST /me/email-change/confirm` `{code}` → `200`, `Data[ProfileOut]`.
  Locks the open request (`404` if none). An expired code or a wrong
  code returns `422 CODE_INVALID` (new `ErrorCode`, one code for both
  so the reply leaks nothing). Before raising, it increments
  `failed_attempts`, cancels the request on the fifth failure, and
  commits, so the count survives the error. On a match, checks
  `email_taken` again (`409 USER_EXISTS` if another user took it
  since), then calls `pa_identity.change_email(users.public_id,
  new_email)`. If Cognito refuses the address, it returns
  `409 USER_EXISTS` and changes nothing. Otherwise it sets
  `users.email` and `practitioners.correspondence_email` and
  `contact_entered_by`, sets `confirmed_at`, writes history for all
  three rows, emits `practitioner.profile_changed` and a new
  `practitioner.email_changed`, and commits.

**File**: `engineering/api/licensing_api/dependencies.py`

- `get_pa_identity(request)`: the PA pool's `IdentityProvider`, which
  the app creates at start-up as the Worker does. Tests replace it with
  a fake.

#### 5. Cognito and the Worker

**File**: `engineering/api/licensing_api/identity.py`

- `IdentityProvider.change_email(public_id, new_email)`:
  `admin_update_user_attributes(Username=str(public_id),
  UserAttributes=[email, email_verified=true])`. Setting the same
  values again does nothing, so a repeated confirm needs no check.
  Cognito's `AliasExistsException` becomes `EmailInUseError`, which
  confirm turns into `409 USER_EXISTS`.

**File**: `engineering/infrastructure/iac/components/app/opentofu/cognito.tf`

- `ecs_task_cognito` allows `cognito-idp:AdminUpdateUserAttributes` on
  the PA pool; its comment says the API makes this call.

**File**: `engineering/api/licensing_api/notifications/accounts.py` (new)

- Handler `notifications.send_email_change_code` on
  `practitioner.email_change_requested`. If the request is no longer
  open, it does nothing. If the new address belongs to another user, it
  emails the new address `email_change_address_in_use` and sends no
  code. It leaves the request open, so confirm refuses every code with
  the same `422` as for a free address, and a `404` never tells the PA
  the address is taken (raised in review of PR #348). Otherwise it creates the code, stores its hash and
  `code_expires_at = now + 15 minutes`, and queues `email_change_code`
  to the new address and `email_change_requested_notice` to the old
  one.
- Remove `practitioner.email_change_requested` from
  `_EVENT_TYPES_WITH_NO_HANDLER` in `tests/test_event_catalogue.py`.
  Add `practitioner.email_changed` to `EventType`, to FLOW-07, and to
  that list, since nothing handles it yet.

**File**: `engineering/api/licensing_api/notifications/sender.py`

- When an `email_change_code` email is sent, or fails for good, the
  sender removes `code` from its `context` in the same update, so the
  live code is not left in the table.

#### 6. Templates

**Files**: `engineering/api/licensing_api/notifications/templates/`
`email_change_code`, `email_change_requested_notice`,
`email_change_address_in_use` (`.txt` and `.html`, the `pa` layout),
with snapshot tests in `tests/test_email_render.py`.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/api && just test-coverage` (includes the code at
  14:59 and 15:00 after sending; one wrong code leaves
  `failed_attempts` at 1 when read back; five wrong codes cancel the
  request and the right code then returns `404`; a second request
  cancelling the first; a taken address; Cognito refusing the address
  returns `409` and leaves `users.email` unchanged; confirm calls
  Cognito with the user's `public_id`; a sent or failed code email no
  longer holds the code; the handler run twice)
- [x] `cd engineering/api && just lint`
- [ ] `just security` (repo root)

#### Manual Verification

- [x] With `just dev` and `just worker`, the code arrives in maildev at
  the new address and the notice at the old one, and the code email's
  `notifications.context` no longer holds the code
- [x] After confirming, signing in with the new email works and the
  old email does not

**Implementation Note**: pause for manual confirmation before the next
phase.

---

## Phase 3: Profile history and stamps on the staff record

### Overview

The staff view of a PA's record shows address, phone, and email changes
with their dates, and each field group's verification stamp beside its
values.

### Changes Required

**File**: `engineering/api/licensing_api/repo/practitioner_record.py`

- `RecordEventKind` gains `address_changed`, `phone_changed`,
  `email_changed`.
- `_list_profile_changes(session, practitioner)` reads
  `practitioners_history` rows whose `updated` or `removed` keys include
  a `residence_*` field, `phone`, or `correspondence_email` (Rule 4
  §4.3(e)(1)–(2)), one event per kind per row. `list_record_events`
  merges them in date order.

*Changed while building*:

- Profile changes are listed for a PA with no application too, so
  `list_record_events` takes `application: ParticipationApplication |
  None`.
- Filling in an empty address or phone is not a change; otherwise every
  PA's history would open with their first address. Setting the first
  correspondence email is a change, because until then the PA's email
  was their sign-in email.
- The row recording a practitioner's creation is skipped in Python: its
  `previous` is stored as JSON `null`, which an SQL `IS NOT NULL`
  does not exclude. The manual check found this against the seeded
  data, where it showed an `email_changed` row for every PA.

**File**: `engineering/api/licensing_api/routes/application_review.py`

- `PersonalInformationOut` gains `phone`, `npi`,
  `nccpa_certification_status`, `nccpa_certification_expires_on`, and
  `verified: dict[str, GroupVerification]`, keyed by group, with
  `state_code`, `verified_at`, and `entered_by` (the PA's legal name, a
  staff member's name, or null for the system).
  `build_personal_information` fills them from the existing
  `eligibility_decision.PROFILE_FIELD_GROUPS`. The application case
  shows the same fields.
- `PERSONAL_INFORMATION_EXAMPLE` is shared by the case's and the
  record's OpenAPI examples.

`routes/practitioner.py:_get_names_for_history` already names the PA;
no change.

*Changed while building*: the client gets labels for the three new
history kinds in `i18n/en/review.json`, because its type check requires
a label for each kind; the record page shows them with no other change.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/api && just test-coverage` (a verified PA changes
  their address: the record shows `address_changed` and the stamp is
  unchanged; a state outside the PA's relationships gets `404`)
- [x] `cd engineering/api && just lint`
- [x] `cd engineering/client && pnpm exec tsc --noEmit && pnpm lint &&
  pnpm test:coverage`

#### Manual Verification

- [x] The record JSON for the seeded demo PA shows the change after a
  PATCH (Kansas staff decided Rae Review eligible, Rae changed their
  address: `address_changed` by Rae Review, every group stamped by
  Kansas, `entered_by` Rae for residence and contact; Oklahoma staff got
  `404`)

---

## Phase 4: "Your profile" for a PA, and the address change

### Overview

PR1 and PR2, with the menu item and the name link.

### Changes Required

- `client/src/lib/navigation.ts`: `profile` key, `/profile`, last in
  every portal's items; label in `i18n/en/shell.json`.
- `client/src/components/AppShell.tsx`: the signed-in name becomes a
  link to `/profile` (`.usa-nav__secondary-links a` style).
- `client/src/lib/profile.ts`: `loadProfile`, `saveProfile`,
  `requestEmailChange`, `confirmEmailChange` wrapping `api` with
  `responseDataOrThrow`; `lib/application.ts` imports `loadProfile` and
  `saveProfile` from here.
- `client/src/app/profile/page.tsx` (PR1): `/profile` picks the PA or
  staff view from `portalFor`. The PA view lists sign-in details (email,
  password, sign-in code), contact details with "Change" (address,
  phone), the 30-day line (Rule 3 §3.4(a)(3)), the fields the state
  verified with the date, "To change any of these, update them with
  {state}.", and how to change the state of qualifying license.
- `client/src/app/profile/address/page.tsx` (PR2): `AddressFields` in
  a settings form with the line about legal papers by mail; Save
  returns to `/profile` with a success alert.
- `client/src/app/profile/phone/page.tsx`: the same form for the phone.
- New `i18n/en/profile.json`, registered in `i18n/config.ts`; page
  stories in `stories/pages/`; tests beside each page.

*Changed while building*:

- The phase is two PRs, to stay under 600 lines: "Your profile", the
  menu item, and the name link; then the address and phone pages, which
  add "Change" beside the address and phone.
- The menu item and the name link are for PAs only. Staff get them in
  phase 6 with SP1, so `/profile` shows only the PA view for now.
- `lib/profile.ts` holds `loadProfile`, `saveProfile`, and
  `formatPhone`. `requestEmailChange` and `confirmEmailChange` come in
  phase 5, with the pages that call them.
- `AddressFields` is a general address with a country and no state
  list, so PR2 uses the application's residence fields instead, moved
  to `components/ResidenceFields.tsx` and shared by both pages. Their
  labels moved from `application.json` to `address.json`.
- The page lists only the details a state has verified, as PR1 does.
  The PA sees the ones not yet verified in their application.
- The phone page leaves the phone rule to the API: a `422` shows "Enter
  a US phone number with 10 digits" next to the field.
- The wording matches the Figma frames. The SCRUM-106 handoff note
  supplied it before the frames were reachable.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit`
- [x] `cd engineering/client && pnpm test:coverage`
- [x] `cd engineering/client && pnpm build`

#### Manual Verification

- [x] With `just up`, demo PA Avery Active (stamped verified by Kansas
  in the local database) opened "Your profile" from the menu, changed
  the address and phone, and saw each saved, in Playwright with the
  axe scan passing on every page; a 7-digit phone showed the field
  error; the name in the header opened the profile
- [x] PR1 and PR2 match their frames: checked against the Figma
  frames on 2026-12-16, and the differences fixed in parts 5 and 6.
  PR1 keeps the frame's `{data system email}` placeholder, and lists
  every detail the state verified, not only the frame's four.

---

## Phase 5: Email and password changes in the client

### Overview

PR3, PR3b, and a password change page used by PAs and staff.

### Changes Required

- `client/src/app/profile/email/page.tsx` (PR3): the new address; on
  Continue calls `requestEmailChange` and goes to the confirm page.
- `client/src/app/profile/email/confirm/page.tsx` (PR3b): the code
  ("The code works for 15 minutes."), "Send a new code" (a new
  request); on success returns to `/profile` with "Your email address
  is changed. Use it the next time you sign in." `CODE_INVALID` shows
  next to the field. `USER_EXISTS` says the address can't be used and
  links back to PR3 to enter another; the PA's email is unchanged.
- `client/src/lib/auth.ts`: `changePassword(current, next)` through
  `CognitoUser.changePassword` for the signed-in user; Cognito's
  errors mapped to field messages (wrong current password, password
  rule, too many attempts).
- `client/src/app/profile/password/page.tsx`: current and new password.
- Check against `amazon-cognito-identity-js`'s docs (Context7) before
  writing `changePassword`, and confirm Floci supports it.
- Check that the session still refreshes after the email change; if it
  does not, sign the PA out after confirming, with a message to sign in
  with the new address.

*Changed while building*:

- PR3 and PR3b are two steps of one page, `/profile/email`. The new
  address stays in the page's state, so it never goes in a URL or the
  browser's history. The code step also has "Use a different email
  address", for a mistyped address.
- The API answers `422` both for an address that isn't one and for the
  PA's current address, so one message covers both.
- `useChange` in `app/profile/` holds a change page's fix, failure, and
  saving state for the email and password pages; `ChangeForm` takes an
  intro and the submit button's words; `TextField` takes
  `autoComplete`.
- The session refreshes after the email change: the library stores the
  session under the Cognito user ID, not the email. No sign-out needed.
- Floci supports `ChangePassword`.
- The local Cognito keeps each authenticator key under the email the
  user was created with, so `authenticatorCode` in the e2e fixtures
  needs the old address after an email change. Phase 7 handles this.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit`
- [x] `cd engineering/client && pnpm test:coverage`

#### Manual Verification

- [x] With `just up`, demo PA Avery Active changed their password (a
  wrong current password and a short new one each showed the field
  error) and their email (a wrong code showed the field error), saw the
  session refresh after the change, and signed in with the new email
  and password; the old email and the old password were refused; axe
  passed on every page
- [x] PR3 and PR3b match their frames: checked against the Figma
  frames on 2026-12-16, and the differences fixed in part 7. PR3b keeps
  "Use a different email address", which the frame does not have.

---

## Phase 6: The staff profile, and history on the staff record

### Overview

SP1, and the staff record page shows phase 3's history and stamps.

### Changes Required

- `client/src/app/profile/page.tsx`, staff view (SP1): name, email,
  password with "Change"; "To change your name or email address, ask
  {your state's administrator | the Commission}."
- `client/src/app/applications/case/CaseSections.tsx`
  (`PersonalInformation`): phone, NPI, NCCPA status and expiry, and
  "Verified by {state} on {date}" under each verified group.
- `client/src/app/practitioners/record/page.tsx` and
  `i18n/en/review.json`: labels for `address_changed`, `email_changed`,
  `phone_changed`.

*Changed while building*:

- SP1's wording is "To change your name or email address, contact your
  administrator.", one line for state and Commission staff alike.
- Staff get "Your profile" in the header's links, as SP1 shows. The page
  waits for `/api/me` and shows the PA or the staff view by the user's
  permissions; the staff view needs no API call.
- The stamp is a line under the value of each item in a verified group,
  "Entered by {name}. Verified by {state} on {date}.", rather than a
  heading per group, because the table lists items, not groups. Items
  are ordered by group. `useRecordFromAddress` returns the states it
  already loads, so a group another state verified names that state.
- When the PA changed an address, phone, or email after a state verified
  it, the stamp says when, so it doesn't read as the state verifying the
  new value. The API's `verified` stamps gain `changed_at` for this.
- The history labels were added in phase 3; "Phone changed" is now
  "Telephone number changed", matching the PA's pages.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit`
- [x] `cd engineering/client && pnpm test:coverage`

#### Manual Verification

- [x] SP1 matches its frame: checked against the Figma frame on
  2026-12-16. A verified PA's address change shows on the record beside
  the stamp: the record page test covers the page, and phase 3's manual
  check covers the API's answer.

---

## Phase 7: End-to-end tests

### Changes Required

**File**: `engineering/e2e/tests/pa-profile.spec.ts`

- "A PA changes their address and the state sees it on the PA's
  record" (demo verified PA, then a staff sign-in).
- "A PA changes their email address with the emailed code and signs in
  with it", and "A wrong code is refused" (with `latestEmailedCode`).
- "A PA changes their password".
- "A verified detail has no Change link".

**File**: `engineering/e2e/tests/staff-profile.spec.ts`

- "Staff see their profile and change their password", and "A wrong
  current password is refused".

Every page visited runs `expectAccessible`.

*Changed while building:*

- The email and password tests create a PA each run, so the demo PAs
  other specs sign in as keep their email and password. Signing in
  after a change uses the authenticator key the test set up.
- The emailed code comes from maildev (`latestCodeEmailedByApi`): the
  API sends it, not Cognito. CI's e2e job now starts the Worker, which
  sends that email and changes the sign-in account; the test waits for
  the local Cognito to hold the new address before signing in.
- `just seed demo` marks each PA Kansas found eligible as verified by
  Kansas, as a real decision does, so "A detail Kansas verified has no
  Change link" (Enzo Encumbered) and the stamp on Avery Active's record
  have data to show.
- The staff tests use the spare Commission admins: `casey.admin` changes
  their password, so the README lists it among the tests that need a
  reset; `devon.admin` mistypes theirs. The profile itself is checked
  as `oklahoma.staff`, so each staff test signs in as a different user.
- The suite found two bugs from earlier parts, fixed in their own
  branches: the header's name link was empty for a PA with no name
  (part 5), and part 6's "Street address line 2" label broke
  `application.spec.ts`.

### Success Criteria

#### Automated Verification

- [x] The e2e suite passes locally with `just up` (43 tests)
- [x] The e2e suite passes in CI

---

## Testing Strategy

### API Tests

- Each new field saved, returned, and recorded in history with
  `<group>_entered_by`; each fixed field refused once verified; address,
  phone, and email still editable after verification with the stamp
  kept and `practitioner.profile_changed` emitted.
- Email change: request, resend cancelling the first, rate limit,
  same address, code at the last valid second and the first expired
  one, five failures, confirm with nothing open, address taken between
  request and confirm, handler idempotence, Cognito failure leaving
  the delivery to retry.
- Staff record: profile events in date order; `404` outside the
  state's relationships.

### E2E Tests

As phase 7.

### Manual Testing Steps

1. `just up`; sign in as the seeded verified demo PA.
2. Open "Your profile"; check verified rows have no "Change".
3. Change the address; sign in as the state's staff and open the PA's
   record; check the change and the stamp.
4. Change the email; read both emails in maildev; confirm; sign out
   and sign in with the new email.
5. Change the password as the PA and as staff.

## Security Impact Assessment

- **Data**: legal names, phone, NPI, education, NCCPA details (private
  tier); the PA's email, which is also their sign-in; a one-time code.
- **Flow**: browser → API (`/me/profile`, `/me/email-change`) →
  Postgres and Cognito; Worker → SMTP/SES. Staff read the profile
  through the existing state-scoped record route, audit-logged as
  `practitioner.read`.
- **Protection**: TLS on every hop; a PA reaches only their own record;
  the request stores only the code's hash; the code is single-use, 15
  minutes, 5 tries, and new requests are limited to 5 an hour; codes and
  addresses are never logged or put in event payloads; the confirm
  reply does not say whether a code was wrong or expired; the request
  reply never says whether an address has an account.
- **What could go wrong**:
  - Account takeover through the email change. A takeover needs the
    PA's session (password and TOTP); the old address is told at once,
    so the PA can act.
  - The code sits in the queued notification's context until the
    email is sent or fails for good, then is removed. Until then it is
    useless without the PA's session, and expires in 15 minutes.
  - Cognito refuses the new email (`AliasExistsException`, an
    unconfirmed sign-up holding it). Confirm returns `409` and saves
    nothing; the PA keeps signing in with the old address.
  - Cognito changes the email but the commit then fails. Confirming
    again completes the change (see Decisions).
  - Guessing the code. Each wrong guess is committed before the error
    is returned, so the fifth cancels the request.

## Dates and Deadlines

The code's 15-minute window is an instant comparison in UTC
(`utc_now()` against `code_expires_at`), not calendar arithmetic. Tests
freeze time at 14:59 and 15:00 after the code is sent. NCCPA expiry is a
`DATE` the PA enters; no deadline is computed from it here.

## Migration Notes

One migration adds `email_change_requests`. It is
additive, so the running release ignores it; no populated table is
rewritten or locked.

## Documentation Updates

- New `engineering/docs/profile.md`: the fields a PA enters, which are
  fixed once verified, the email change and its events, and what the PA
  sees when Cognito refuses an email.
- `engineering/docs/data-model.md`: `email_change_requests`.
- `engineering/docs/notifications.md`: the three new emails; line 44
  updated.
- `engineering/docs/roles-and-permissions.md`: the `/me/email-change`
  routes.
- FLOW-07: `practitioner.email_changed`.
- Docstrings on every new public function; JSDoc on every new export.

## Performance Considerations

None of note. The profile history read filters one practitioner's
history rows, already indexed by `entity_id`.

## Follow-up tickets

- SCRUM-253: collect the PA's SSN (ADR-0007).
- SCRUM-208: commented that `context.py:_first_sign_in` meets most of
  it; close or trim once the client's redirect is checked.

## References

- Original issue: SCRUM-107
- Part 1: PR #210; the field-group contract: PR #193
- Similar implementation: `engineering/api/licensing_api/identity.py`
  (the Cognito client), `engineering/client/src/app/settings/page.tsx`
  (settings form)
