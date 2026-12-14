# State Configuration, License Records, and Review Actions (Epic 7 Contract Step) Plan

## Overview

This plan fixes what epic 7's builds (SCRUM-115, SCRUM-116, SCRUM-117) and the epics that read them (8, 9, 13) build against:

1. **State configuration.** The fields a state and the Commission configure, and the one function epic 8 calls to price a privilege.
2. **The license-record service.** Its signature, its match keys, what it emits, and how it classifies a change. Epic 7 writes licenses through it by hand and epic 13 by upload and API.
3. **Review actions.** What each of the SQL's actions requires, what it sets, and which event it emits.

It is a contract step. It ships documentation, two new event types, and one test that keeps FLOW-07 equal to `EventType`. The schema changes and the service itself belong to the builds.

## Related

- Jira: SCRUM-114 (epic SCRUM-94). Blocks SCRUM-115, SCRUM-116, SCRUM-117, SCRUM-120, SCRUM-125, SCRUM-147. Built on SCRUM-77 and SCRUM-109.
- Spec: epic 7 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md); S-01, L-01, L-02, L-05, L-06 in [`mvp-ticket-breakdown.md`](../../../../../product/backlog/mvp-ticket-breakdown.md)
- Flows: [FLOW-02](../../../../../product/context/flows/02-sql-eligibility-verification.md) (review actions), [FLOW-06](../../../../../product/context/flows/06-state-machines.md) (application moves, unchanged), [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md) (events)
- Rules: Rule 4 §4.3(c)(11) (license data), §4.3(c) (the SQL verifies and submits), §4.6(a) (state access); Rule 3 §3.4(b) (the SQL's four duties), §3.4(c)(3)–(6) (remote-state proofs), §3.7(a), §3.8; ML §8.B.4 (no CHRI in denial reasons)
- Open questions built to their defaults: Q-04 (in-system verification is the SQL's "verify and submit"), Q-05 (Commission fee $0), Q-08 (denial reasons), TENSION-04 (ingestion writes license fields only)
- ADRs: [ADR-0009](../../../../adrs/0009-route-authorization-and-change-context.md), [ADR-0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md) (a linked license forms `holds_license_in`)
- Area: api (docs and flows, plus `EventType`)

## Decisions (agreed 2026-12-03)

1. **Auto-link on one exact match.** The service links a license to a PA when its match keys identify exactly one PA. With no match, several matches, or keys that disagree, it stores the license with no PA. The SQL links it while verifying.
2. **License events:** `qualifying_license.recorded` (created, or first linked to a PA), the existing `.status_changed` (the state-reported status changed), and `.renewed` (`expires_on` moved later). The new two are history only for now.
3. **Verify license and record the background-check date emit no event.** Nothing reacts to them. History is the record, and the timeline reads history.
4. **One contacts table.** `state_contacts` gains the `administrator` purpose, one row per state, with nullable `name` and `phone`: the "Contact for other states" on ST2 and the directory on ST3. Amended 2026-12-07 to follow the set-up frames: no `reports` purpose, no `role`, and no Commission rows, since no frame draws them. Report recipients belong to the reports ticket, and the Commission's email stays `COMMISSION_OPS_EMAIL`.
5. **A state may be live without accepting applications to join (agreed 2026-12-07).** ST1 draws "Can be a state of qualifying license" per state, such as "Not yet: background check not in place". `states` gains `accepts_sql_applications` (BOOLEAN) and `sql_applications_note` (TEXT, NULL), set by the Commission. An application naming a state that does not accept them as its state of qualifying license is refused, as a non-live state is today.

Defaults taken without a separate decision:

- **Find-or-create applies to the license.** A license is found by `(state_code, license_number)`. The service never creates a practitioner (ingestion creates no accounts).
- **A linked license never moves to another PA.** A write whose keys point elsewhere links nothing and reports it.
- **The service never sets or clears `verified_by`/`verified_at`.** Only the SQL's verify action stamps them. A later write keeps the stamp, as a PA's profile edit does (FLOW-02), and history shows what changed since.
- **`source` is the route of the latest write.** History keeps each write's route.
- **Holding a change is ingestion's decision.** Epic 13 checks for an active privilege before it calls the service. The service itself never holds a change.
- **Practice requirements are a URL or one document, never both.** `states` gains `practice_requirements_document_id`, with a CHECK that at most one is set.
- **A state's attestation for a proof has the code `<requirement>_<state>`, such as `jurisprudence_ks`.** The attestations primary key is `(code, version)`, so each state needs its own code.
- **One PA licensing board per state (agreed 2026-12-07).** The model legislation allows several (ML §2.L), demo participants said some states have two, and Question Tracker Q44 asks how to support them. Q44 is open and may be post-MVP, so licenses stay keyed by state and nothing here names a board. SCRUM-230 picks it up if Q44 lands in scope.

## Constitution Check

- **II (the API is the only authority):** fees, match results, and the license classification are computed in the API. `fee_in_force` is what the privilege checkout's fee summary reads.
- **VI (the record is the audit trail):** every service write is one history row plus the events in decision 2, in the caller's transaction. Verify license and record the background-check date are history only (decision 3). Each event type is listed in FLOW-07 and has a named owner (`tests/test_event_catalogue.py`).
- **VII (least privilege):** auto-linking forms `holds_license_in`, which opens a PA's private record to that state. The match requires exactly one PA on keys that all agree; see the Security Impact Assessment.
- **IX (plans link to specs):** this plan links the spec and flows. The rule citations go in FLOW-02 and the data model, where the rules are transcribed.
- **XI (prose earns its keep):** the review actions and license-record rules go in FLOW-02, the fee rule in FLOW-03, and only built columns in the data model. Nothing goes in the platform contract, which is not for business logic. Engineering docs cite no tickets or backlog files (SCRUM-212).
- **XV (reviewable PRs):** about 10 lines of production code.

## Current State

- `states` has membership, go-live, `practice_requirements_url`, and four proof requirements (`none`, `attestation`, `proof_upload`). A practice-requirements document is a `documents` row with `owner_type = 'state'`, but nothing says which document is current.
- `fees` is versioned by `effective_from`. A row with no state is the Commission's. Nothing reads "the amount in force on a day".
- `state_contacts` holds email addresses for the purposes `applications`, `privileges`, and `discipline`. It has no names or phones, no reports list, and no Commission rows. The Commission's email is the `COMMISSION_OPS_EMAIL` setting (`notifications/recipients.py:82`).
- `qualifying_licenses` is unique on `(state_code, license_number)`, and `practitioner_id` is nullable. `source` is `manual`, `upload`, or `api`. Nothing writes a license yet except the demo seed.
- `EventType` has `qualifying_license.status_changed`, and `send_license_status_changed` emails the PA and remote states. It returns early for an unlinked license.
- The SQL's review moves (`info_requested`, `eligible`, `denied`, `eligibility_withdrawn`, the 60-day `withdrawn`) are in `APPLICATION_TRANSITIONS` and have their events and emails. FLOW-02 sketches the actions as a sequence diagram but has no table of preconditions.
- No test keeps FLOW-07's table equal to `EventType`. `test_events.py` guards removals only.

## Desired End State

The docs and code below hold the contract, and SCRUM-115, SCRUM-116, SCRUM-117, and SCRUM-147 can each start from them without asking anything this plan answers. `just lint`, `just test-coverage`, and `pre-commit` pass.

## What We're NOT Doing

- Migrations: the `state_contacts` columns, the `practice_requirements_document_id` column, and the Commission rows are SCRUM-115's.
- The license-record service, `fee_in_force`, and the classification function: SCRUM-116 and SCRUM-115 write them with their tests. Principle IV rules out committing stubs.
- Routes, request and response shapes, and screens (SCRUM-115, SCRUM-116, SCRUM-117).
- Unlinking a license that was linked to the wrong PA: SCRUM-116 decides the staff action. A follow-up ticket records it.
- Adverse-action, SII, and cascade events (SCRUM-125), and ingestion's batch, schema, and held changes (SCRUM-147).
- Retiring `COMMISSION_OPS_EMAIL`.

## Changes

### 1. Events

**File:** `engineering/api/licensing_api/repo/domain_event.py`

Add `QUALIFYING_LICENSE_RECORDED = 'qualifying_license.recorded'` and `QUALIFYING_LICENSE_RENEWED = 'qualifying_license.renewed'` after `QUALIFYING_LICENSE_STATUS_CHANGED`.

**File:** `engineering/api/tests/test_events.py`. Add both to `_SHIPPED_EVENT_TYPES`.

**File:** `engineering/api/tests/test_event_catalogue.py`. Add both to `_CONSUMED_ELSEWHERE` as `'history only'`.

**File:** `product/context/flows/07-domain-event-catalogue.md`

- Add rows for `qualifying_license.recorded` (producer L-01 / L-02; history only) and `qualifying_license.renewed` (L-01 / L-02; history only; A-05 reads the license's expiry, not the event).
- Make `qualifying_license.status_changed` emit only when the state-reported status changes.
- Update the deferred-events paragraph: ingestion writes through the license-record service, so it emits the same three events.

**File:** `engineering/docs/notifications.md`. Add the two events to the "send no notification" sentence.

No new test: `tests/flows/test_flows_match_the_code.py::test_event_types_match_the_flow_07_catalogue` already fails when FLOW-07's pilot table and `EventType` differ (SCRUM-212 moved it out of what is delivered).

### 2. The license-record service

**File:** `product/context/flows/02-sql-eligibility-verification.md`. The service's behaviour goes in the "License records" section: match keys, linking, no relinking, the verification stamp, who may write, `source`, events, the kind of change, and holding a change. The flows are the source of truth for business logic, and `platform-contract.md` says it is not for business logic (SCRUM-109 moved the application transitions out of it for the same reason).

**File:** `product/context/flows/03-payment-and-remote-state-issuance.md`. A "Fees in force" section: the fee on the day of checkout, the Commission's $0 default, and no default for a state.

The signatures below are SCRUM-115's and SCRUM-116's starting point and are not delivered. SCRUM-116 documents the service in `engineering/docs/qualifying-licenses.md` when it builds it, as the documents feature did with `documents.md`.

| Function | Module | Contract |
|---|---|---|
| `record_license(session, ctx, *, state_code, fields, source, match=None, practitioner_id=None) -> RecordedLicense` | `repo/license_record.py` | Finds the license by `(state_code, fields.license_number)` or creates it, writes `fields` and `source`, and links a PA: `practitioner_id` when given (the SQL verifying a known PA), otherwise the single PA `match` identifies. Never creates a practitioner and never relinks a license; returns `link_conflict=True` instead. Never touches `verified_by`/`verified_at`. In the caller's transaction: one history row, then `qualifying_license.recorded` on create or first link, `.status_changed` when `state_reported_status` changes, and `.renewed` when `expires_on` moves later. Payloads carry `qualifying_license_id` and `practitioner_id`. Nothing changed: no history, no event, and `changes` is empty |
| `find_practitioner(session, match) -> int \| None` | `repo/license_record.py` | The one practitioner the keys identify, or None. NPI on its own matches `practitioners.npi`. Otherwise legal first and last name (trimmed, case-insensitive), `date_of_birth`, and `practitioner_ssn.ssn_last4` must all be given and all match. When both sets are given they must name the same PA. No match, several matches, or a disagreement is None |
| `classify_license_change(previous, updated) -> frozenset[LicenseChange]` | `repo/license_record.py` | From a history row's `previous` and `updated`: `renewal` (`expires_on` later), `deactivation` (status leaves `active`, or `terminated_on` set), `reinstatement` (status returns to `active`), or `other` |
| `fee_in_force(session, *, state_code, fee_type, on) -> int` | `repo/fee.py` | Cents in force on `on`: the latest row on or before it. With no row, the Commission's fee is 0 (Rule 6 has set none) and a state's raises `FeeNotSetError`. A state cannot go live without a privilege fee in force |

The types it uses:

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
    link_conflict: bool                # the keys named a PA other than the one linked
    changes: frozenset[LicenseChange]  # empty when the write changed nothing

class LicenseChange(StrEnum):
    RENEWAL = 'renewal'
    DEACTIVATION = 'deactivation'
    REINSTATEMENT = 'reinstatement'
    OTHER = 'other'
```

The service has no HTTP concerns, so it lives in `repo/` (Principle I). The caller checks its user's `write` grant in `state_code`, or the machine credential's state.

### 3. State configuration

The data model and notifications docs describe the system as built, and they are delivered to the client. So only what exists goes in them now: the attestation code convention, the one-board assumption on the license key, and what `source` and `verified_by` mean. SCRUM-115 adds the rest to `data-model.md` and `notifications.md` with its migration, from the shape below.

**File:** `engineering/docs/data-model.md`

- `states`: add `practice_requirements_document_id` (FK `documents`, NULL), with a CHECK that it and the URL are not both set. The current document is the one this column names; earlier ones stay attached as history. A `proof_upload` or `attestation` requirement needs, for `attestation`, a current privilege attestation with code `<requirement>_<state lowercase>` and that `state_code`.
- `states`: add `accepts_sql_applications` (BOOLEAN NOT NULL DEFAULT FALSE) and `sql_applications_note` (TEXT, NULL), set by the Commission.
- `state_contacts`: purposes become `applications`, `privileges`, `discipline`, and `administrator`. Add `name` and `phone` (TEXT, NULL), required for `administrator`, and at most one `administrator` row per state. Tier: internal, except `administrator` rows, which every state and Commission user reads in the member-contacts directory.
- `fees`: the amount in force is read with `fee_in_force` (SCRUM-115). The rule is in FLOW-03.

**File:** `engineering/docs/notifications.md`

Recipients: `administrator` contacts receive no event email. The Commission's recipient stays `COMMISSION_OPS_EMAIL`.

**File:** `engineering/docs/roles-and-permissions.md`

No change: the matrix already has `/states/{st}/settings` (fees, proofs, contacts, practice requirements), `/states/{st}/member-contacts`, and `/commission/settings`.

### 4. Review actions

**File:** `product/context/flows/02-sql-eligibility-verification.md`

Add a "Review actions" table under the diagram. Each action is taken by a `write` user in the application's `sql_state_code`, in one transaction:

| Action | Allowed while | Requires | Sets | Event |
|---|---|---|---|---|
| Verify license and confirm identity | `submitted`, `info_requested` | — | Links the license through `record_license(..., practitioner_id=, source='manual')`; `qualifying_license_id`, `license_verified_at/by`; the license's `verified_by/at`; `verified_by_state/at` on all five profile groups [R4 §4.3(c)] | None (history); the service's own license events |
| Record background-check completion | `submitted`, `info_requested` | A date not after today | `cbc_completed_on` only [R4 §4.2] | None (history) |
| Attach a verification document | `submitted`, `info_requested` | The state's own clean upload | Attaches it to the application [R4 §4.3(e)(4)] | None (document history) |
| Request information | `submitted` | A note | `info_requested`, `request_note` | `application.info_requested` |
| Decide eligible | `submitted` | Verified license, CBC date | `eligible`, `decided_at/by`, `practitioner.current_sql_state_code` | `application.eligible` |
| Deny | `submitted` | An `eligibility` reason code, never CHRI [ML §8.B.4] | `denied`, reason, `decided_at/by` | `application.denied` |
| Withdraw eligibility | `eligible` | A reason | `eligibility_withdrawn`; `deactivate_privileges(reason='eligibility_withdrawn')` in the same transaction [R3r §3.9(b)] | `application.eligibility_withdrawn`, plus `privilege.deactivated` per privilege |
| 60-day withdrawal (job) | `info_requested` | 60 days after `opened_at` [R3r §3.7(a)(1)] | `withdrawn`, `withdrawn_at` | `application.withdrawn` |

FLOW-02's text keeps its route sketch. Paths are SCRUM-117's to fix inside `/states/{state_code}`. Also replace `cbc_completed_at` with `cbc_completed_on` in the diagram to match the schema.

Add a "License records" paragraph: the match keys, auto-link on one exact match, no relinking, and that an ingested license is the on-file record with its `source`.

## Security Impact Assessment

- **Data:** match keys (name, DOB, SSN last 4, NPI): private tier. The full SSN is never a match key or in an ingestion row. Administrator contacts are internal and visible only to state and Commission users.
- **Auto-link risk.** Linking forms `holds_license_in` (ADR-0021), which lets the license's state read the PA's private record. A wrong link discloses one PA's record to a state, and shows a license on the wrong dashboard.
  - Mitigation: link only on exactly one PA, require every supplied key to agree, and never relink.
  - NPI is self-entered and never verified, so a PA could claim another's NPI. When identity keys are supplied too, they must agree with it. The SQL sees the link and its source on the case view before verifying.
  - Residual: an NPI-only write can link to a PA who entered a false NPI. Correcting a wrong link is a follow-up for SCRUM-116.
- **Event payloads** carry IDs only (`emit` contract). Matching logs never record the keys.
- **Contacts directory:** not reachable by a PA or the public (`read_general`; the route test in SCRUM-115).

## Dates and Deadlines

The background-check date "not after today" uses `compact_today`. The 60-day withdrawal already uses `information_request.resubmit_by`. `fee_in_force` compares DATEs only. This plan adds no new day arithmetic.

## Migration Notes

None in this PR. The SCRUM-115 migration is additive: nullable columns, a looser `state_code`, a widened CHECK, and a replaced unique constraint on a small table. All of it is compatible with the running release.

## Verification

- `cd engineering/api && just lint`
- `cd engineering/api && just test-coverage` (`tests/flows` fails if FLOW-07 and `EventType` differ)
- `pre-commit run --files <changed files>`
- Manual: delete the `qualifying_license.renewed` row from FLOW-07, and `test_event_types_match_the_flow_07_catalogue` fails.

## Follow-ups (Jira, linked to SCRUM-114)

- SCRUM-226: let state staff correct a license linked to the wrong PA (Relates SCRUM-116).
- SCRUM-230: support a state with more than one PA licensing board, once Question Tracker Q44 is answered.
