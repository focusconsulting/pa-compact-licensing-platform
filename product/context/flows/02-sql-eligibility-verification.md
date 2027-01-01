---
artifact: flow
flow-id: FLOW-02
title: SQL eligibility verification (Phase 1, state side)
status: draft
authored-by: CTO (Kalish)
last-revised: 2026-12-17
sources:
  - product/context/research-corpus/sources/pa-compact-model-legislation.md
  - product/context/research-corpus/sources/pa-compact-rule-2-and-3-drafts.md
  - product/context/research-corpus/sources/pa-draft-rules-2_3_5.md
  - product/context/research-corpus/sources/rules-committee-feb-9-2026-minutes-amended-approved.md
  - product/context/research-corpus/sources/minutes-august-25-2025-rules-committee-amended-approved.md
rules-cited: [R4 §4.3(c), R4 §4.3(e), ML §4.A, ML §8.B.4, R2r §2.1, R3r §3.4(a)(4), R3r §3.4(b), R3r §3.6, R3r §3.7(a)(1), R3r §3.8(a), R3r §3.9(b), R4 §4.6(a), R5 §5.2(g), R5 §5.3(c), R5 §5.3(e), R5 §5.6(a)]
tickets: [L-01, L-03, L-04, L-05, L-06]
decisions: [D2, D9, D15]
open-questions: [Q-04, Q-07, Q-08]
see-also: [FLOW-01, FLOW-05, FLOW-06, compactconnect-crosswalk §4.3-§4.4]
atoms: [ATOM-GOV-ML-05, ATOM-GOV-ML-06, ATOM-GOV-ML-14, ATOM-GOV-R23-01, ATOM-GOV-R3-01, ATOM-GOV-R23-06, ATOM-GOV-R23-13, ATOM-GOV-R23-14, ATOM-GOV-R4-01, ATOM-GOV-R4-05, ATOM-GOV-R5-02, ATOM-GOV-R4-06, ATOM-GOV-R4-12, ATOM-GOV-RFP-02, ATOM-GOV-M0825-01, ATOM-GOV-M0825-04, ATOM-GOV-M0825-03]
tensions: [TENSION-04-state-upload-versus-multi-party-record]
signals: [SIGNAL-the-sql-is-the-sole-eligibility-authority, SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance]
---

> **Needs review (2026-10-01, SCRUM-39).** This file cites five atoms that quoted draft rule text. That text changed when Rules 3 and 4 were adopted on 2026-04-06. `ATOM-GOV-R23-05` is replaced by `ATOM-GOV-R3-01`; `ATOM-GOV-R23-06` is replaced by `ATOM-GOV-R3-02`; `ATOM-GOV-R23-13` is replaced by `ATOM-GOV-R3-04`; `ATOM-GOV-R23-14` is replaced by `ATOM-GOV-R3-05`; `ATOM-GOV-R5-02` is replaced by `ATOM-GOV-R4-01`. The draft and adopted text are side by side in `product/context/evidence/CHANGES-2026-10-01-adopted-rules.md`.  Added 2026-10-02 (SCRUM-39): `ATOM-GOV-M0825-01` is replaced by `ATOM-GOV-M0825-03`, which quotes the full exchange from the same minutes. In it, counsel N. Kalfas says "I do not see how the commission will generate some of this information." The adopted Rule 4.3(c)(14) has the state of qualifying license verify and submit "Any denial of licensure, and the reason(s)". Line 113 of this flow says denials are "Never entered by a state". Added 2026-10-02 (SCRUM-39): `ATOM-GOV-M0825-02` is replaced by `ATOM-GOV-M0825-04`, which adds counsel N. Kalfas's next turn: "allow the state to put in what they have". The adopted rules keep both routes: the state verifies and submits the "Primary residence address of record" (Rule 4.3(c)(6)), and PA changes are kept as history (Rule 4.3(e)(1)). Added 2026-10-02 (SCRUM-39): `ATOM-GOV-R23-01` quotes draft text the adopted rules left out (the tests for picking a state of qualifying license), and has no replacement. See the change index and `TENSION-02`. Added 2026-10-05 (SCRUM-39): the bullet "the 15 fields the SQL 'verifies and submits'" counts the 15 items in the draft rule (draft §5.3(c)). The adopted Rule 4.3(c) has 14: the draft's item (5), "National Provider Identifier Number", was dropped. See `ATOM-GOV-R4-01`. Updated 2026-12-11 (SCRUM-241): citations whose lines still match the adopted text now point to the adopted-rule atoms. The others change when this flow is updated. Remove this note when the file is updated.

# FLOW-02 — SQL eligibility verification

The step with no CompactConnect equivalent (crosswalk §4.4: the nearest thing a CompactConnect state does is tick "compact eligible" on a bulk upload). Rule 3 §3.4(b) assigns the State of Qualifying License four duties, all recorded "through the data system":

1. evaluate eligibility (ML §4.A criteria)
2. run a criminal background check (CBC) within 60 days — **results never enter the system** (R5 §5.2(g))
3. confirm the PA meets one SQL basis in Rule 2 (residence, active practice, employer, tax residence, service member)
4. issue notice to the Commission verifying or denying eligibility

Doing these four things in the case view is also how the SQL "verifies and submits" its lane of the uniform data set (R5 §5.3(c)). The PA entered their uniform data set in Phase 0; the SQL's confirmation on this screen stamps all of it as verified ([below](#uniform-data-set-what-the-sql-owns-after-verification)), and the license fields the SQL enters or links are state-authored from the start (`SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance`).

This flow does not depend on a state upload, but the SOW now anticipates one: §2.1 lists state upload of PA identifying information and licensure data and upload of the uniform data set via API, and §3 Phase 2 lists multi-format ingestion (API and upload) designed against mock data. An ingested license is the "already on file" branch below. The ingestion flow itself is not drawn yet (`README.md`, "SOW alignment"); what the upload is for, and how it sits beside this review, is open in `TENSION-04-state-upload-versus-multi-party-record`.

```mermaid
sequenceDiagram
    autonumber
    participant PA
    participant API
    participant DB
    participant Worker
    participant Email
    participant SQL as SQL staff
    participant SS as State licensing system (offline)

    PA->>API: submit participation application
    API->>DB: application(status=submitted, opened_at)
    Worker->>Email: notify SQL ops list

    SQL->>API: GET /states/{sql}/applications?status=submitted
    SQL->>API: GET /states/{sql}/applications/{id}
    note right of SQL: Sees PA identity incl. NCCPA status, claimed license, SQL basis + docs, attestations, any open SII / adverse actions on file

    alt License already on file (L-01: state entered it earlier, or ingested by upload / API per SOW §2.1)
        API-->>SQL: claimed vs on-file diff highlighted
    else Not on file
        SQL->>SS: look up license in own system (outside our scope)
        SQL->>API: POST /states/{sql}/qualifying-licenses {number, status, issued, expires, unrestricted} (L-01, source=manual)
    end

    SQL->>API: POST .../applications/{id}/license-verified
    API->>DB: application.license_verified_at, license.verified_by, every profile group verified_by_state/verified_at [R5 §5.3(c)]

    note over SQL,SS: CBC happens outside the system (fingerprints via state process, PL 92-544)
    SQL->>API: POST .../applications/{id}/cbc-completed {date}
    API->>DB: cbc_completed_on only — no result stored

    opt Missing info (D15: note + resubmit)
        SQL->>API: POST .../applications/{id}/request-info {request_note}
        API->>DB: status=info_requested, request_note, history, event application.info_requested
        Worker->>Email: "The SQL has a question about your application" (link only, never the note) → PA
        PA->>API: reopen wizard with the note at the top, edit / add documents (D9), resubmit → status=submitted, event application.resubmitted
        Worker->>Email: notify SQL ops list
    end

    alt Eligible
        SQL->>API: POST .../decision {eligible}
        API->>DB: status=eligible, decided_at/by, history, event application.eligible
        Worker->>Email: PA "eligible — you may now apply for privileges"
        Worker->>Email: Commission ops FYI (this IS the "notice to the Commission" in R3r §3.4(b)(4))
    else Denied
        SQL->>API: POST .../decision {denied, reason}
        API->>DB: status=denied, denial_reason (never CHRI), event application.denied
        Worker->>Email: PA "denied — appeal with the SQL under its law" [R3r §3.8(a)]
    end

    note over SQL,API: L-06 — 60 days after opened_at with the SQL's request unanswered, the application shows as incomplete and SQL staff withdraw it by hand. The PA must reapply [R3r §3.7(a)(1)]. No job withdraws it. (A 45-day reminder is deferred, §5.1.)
```

## Review actions

Each action is taken by a user with `write` in the application's `sql_state_code`, in one transaction that writes history. The route paths in the diagram are a sketch; the build fixes them.

| Action | Allowed while | Requires | Sets | Event |
|---|---|---|---|---|
| Request information | `submitted` | A note | `info_requested`, `request_note`. The PA's reply returns it to `submitted`; no limit on rounds, and the 60 days run from first submission | `application.info_requested` |
| Enter the license | `submitted` | The SQL's own record of the license, when it has none under the number the PA gave | A license record (`source=manual`), linked to nobody yet | The license-record service's own events |
| Decide eligible | `submitted` | The tick "I checked the license details and the requirements"; a background-check date not after today; a license to link: the SQL's record, or one FSMB reports from the SQL under the PA's number | `eligible`, `decided_at/by`; the license linked to the PA and marked verified; `verified_by_state/at` on all five profile groups [R4 §4.3(c)]; `cbc_completed_on`, never a result [R4 §4.2(g)]; the PA's `current_sql_state_code`; the SQL's documents attached [R4 §4.3(e)(4)] | `application.eligible` |
| Decide not eligible | `submitted` | The tick; a background-check date; an `eligibility` reason other than "Other", never criminal history [ML §8.B.4] | `denied`, the reason, `cbc_completed_on`, `decided_at/by`; the SQL's documents attached | `application.denied` |
| Withdraw eligibility (staff read "Rescind eligibility") | `eligible` | A reason, which only the SQL sees | `eligibility_withdrawn`, every privilege deactivated with reason `eligibility_withdrawn`, and every open privilege request withdrawn with no refund, in the same transaction [R3r §3.9(b)] | `application.eligibility_withdrawn`, `privilege.deactivated` per privilege, and `privilege.withdrawn` per request |
| Withdraw an incomplete application (SQL staff) | `info_requested` | 60 days after `opened_at` with no resubmission. The PA can still reply until staff withdraw it [R3r §3.7(a)(1)] | `withdrawn`, `withdrawn_at` | `application.withdrawn` |

Checking the license, recording the background-check date, and attaching documents are not actions of their own: they are recorded with the decision, in its transaction (decided 2026-12-14). When the PA submits or resubmits, the Worker looks the PA up with NCCPA and FSMB. The reviewer sees what each returned beside what the PA entered, and a failed lookup never blocks a decision.

## License records

Every license, entered by SQL staff (L-01) or ingested by upload or API (L-02), goes through one license-record service, so the on-file record is the same whichever route wrote it, and the case view labels it with its `source`.

- **Found by state and number.** A license is matched on its state and license number and created if new. The service never creates a PA.
- **Linked on one exact match.** It links the license to a PA when the match keys identify exactly one: the NPI, or the legal first and last name, date of birth, and SSN last four together. When the NPI and the name, birth date, and SSN digits are all given, they must name the same PA. No match, several, or a disagreement leaves the license unlinked until the SQL links it while verifying.
- **Never moved.** A linked license is not relinked to another PA by a later write.
- **The stamp stays.** A later write keeps the SQL's verification, as a PA's profile edit does; history shows what changed since.
- **Who may write.** A user with `write` in the license's state, or that state's own system sending licenses by API.
- **Source.** `source` records how the latest change arrived: `manual` (entered by state staff), `upload`, or `api`. History keeps each one.
- **Events.** `qualifying_license.recorded` when a license is created or first linked, `.status_changed` when the state-reported status changes, `.renewed` when the expiry moves later (FLOW-07).
- **Kind of change.** Each history row is labelled a renewal (expiry moved later), deactivation (status left `active`, or the PA terminated the license), reinstatement (status returned to `active`), or other, so the code that reacts to a license change can tell a renewal from a deactivation.
- **Holding a change.** When a state's upload would change a license that has an active privilege, the upload decides whether to apply it now or wait. The license-record service always applies what it is given.

Linking opens the PA's record to the license's state (R4 §4.6(a)), which is why a match must be unique and exact. The NPI is self-entered and never verified, so the SQL checks the link on the case view before verifying.

## Guardrails the tickets enforce

- Only users with `write` on the SQL state can act; other states see nothing about this application (R5 §5.6(a)).
- `decision` requires `license_verified_at` and `cbc_completed_on`.
- The verdict is immutable; the only later transition is **withdraw eligibility** (FLOW-05).
- The PA's "under investigation" attestation is about the SQL only (Feb 9 2026 minutes) and is cross-checked against open SII the SQL has on file.
- Denial reasons exclude criminal history record information (ML §8.B.4).
- Documents the SQL attaches while verifying are retained as part of the record (R5 §5.3(e)(4), D9).

## SQL ↔ PA communication (decision D15)

**MVP: note + resubmit.** "Request information" stores a `request_note` on the application, flips it to `info_requested`, and emails the PA a link (never the note body). The PA reopens the wizard (L-03) with the note at the top, edits the application, adds documents where the note asks for proof, and resubmits; the application returns to `submitted` and the note and resubmission stay in history. The PA's dashboard timeline (L-04) shows "information requested" with the note. No message thread and no new tables. Remote states have no in-app request at pilot; they use the PA's contact details from the case view (FLOW-03).

**Deferred (§5.1):** a case message thread (`case_messages`, `case_message.posted`) reused on both case views, with attachments. Usability round 2 (Sprint 5) is the gate: it comes back if SQL staff or PAs cannot work the note + resubmit loop, or a remote state cannot issue without asking the PA something in-system.

## Uniform data set: what the SQL owns after verification

The PA enters their uniform data set (Rule 4 §4.3(c)(1)–(10)) in five groups, each stamped with who verified it and when: identity (legal and other names, sex, date of birth, SSN), residence, contact (phone and correspondence email), education, and NCCPA certification. The [data model](../../../engineering/docs/data-model.md#field-groups) lists each group's fields.

- **Only the SQL stamps.** It stamps every group at once when it records the license as verified on this screen, as the application's SQL. That confirmation is its "verify and submit" of these fields.
- **A PA edit keeps the stamp.** The edit is recorded in history and emits `practitioner.profile_changed`, and it reaches every state with a relationship to the PA (`ATOM-GOV-M0825-04`, U-03). Whether a field changed since it was verified is read from history, not stored. The SQL follows up if concerned; a re-verification flag is deferred (§5.1).
- **NPI and the NCCPA lookup are never stamped.** NPI is not in the adopted data set (`ATOM-GOV-R4-01`) and stays optional. The NCCPA lookup result (SCRUM-153) sits beside the certification group with its own source and fetch time, and never overwrites what the PA entered.
- **Change logs come from history.** The address and email change logs (Rule 4 §4.3(e)(1)–(2)) are the residence and correspondence-email changes in the PA's history, dated when they were made.

| Field group | Entered by | Verified by | After verification |
|---|---|---|---|
| The five profile groups above | PA (U-03), or staff on their behalf | SQL, on this screen | PA edits stay PA-owned and keep the stamp |
| License: number, status, issue and expiration dates | SQL (L-01) | — (state-authored) | Only the state updates it (A-01) |
| Adverse actions, SII, licensure denials | SQL (A-02) | — | Only the state |
| Denials, compact-level ineligibility periods | Commission (computed) | — | Never entered by a state (`ATOM-GOV-M0825-01`) |

Residual question for Commission counsel (folded into Q-04): confirm that an in-system verification by SQL staff satisfies "verify and submit" under R5 §5.3(c) and ML §8.B for a state that sends no data feed. The earlier form of this question assumed no state-side feed at pilot; SOW §2.1 and §3 Phase 2 now list state ingestion by upload and API, so Q-04 also has to settle how a field that arrives in a feed is marked verified, and whether a feed alone can stand in for the case-view confirmation.

SOW §2.1 also moves integration with national credentialing organizations into the Commission portal list. SCRUM-153 builds the NCCPA lookup: its result sits beside what the PA entered, and the SQL still verifies the PA's entry here.

## What the SQL staff screen needs (for the wireframe)

A queue with age and a 60-day countdown; a case view with four checklist items (basis, license, CBC, attestations), the request-note control, and one decision control; an audit trail. Borrow CompactConnect's list chrome for the queue (the "Viewing: {filters} ×" chip and "Edit search"; `staff-search-results.png`) and its practitioner-detail layout for the case view (alert banner, breadcrumb, name, state tags, collapsible sections; `staff-practitioner-detail.png`), then add the checklist and controls (crosswalk §4.4). The license entry form (L-01) renders as CompactConnect's `LicenseCard` once saved (crosswalk §4.3). Usability round 2 (Sprint 5) tests this screen specifically.

## Evidence

Atoms are in `product/context/evidence/atoms/`; signals and tensions beside them. Rule section references above resolve to these IDs.

- `ATOM-GOV-R23-06` — the four SQL duties, ending in a notice "through the data system"
- `ATOM-GOV-R23-01` — the SQL designation bases the SQL confirms
- `ATOM-GOV-R3-01` — what the PA submits (sworn statement, CBC via the SQL process, fees)
- `ATOM-GOV-ML-05`, `ATOM-GOV-ML-06` — NCCPA certification and no-conviction eligibility criteria
- `ATOM-GOV-R4-05` — CBC results never enter the system
- `ATOM-GOV-R5-02` — the 15 fields the SQL "verifies and submits"; this screen is where that happens
- `ATOM-GOV-ML-14` — denial reasons exclude criminal history record information
- `ATOM-GOV-R23-13` — 60-day abandonment
- `ATOM-GOV-R23-14` — denial appeal lies with the SQL (confirm the 30-day window before using it in copy)
- `ATOM-GOV-R4-06` — attestations, documents, and PA-provided changes are part of the retained record
- `ATOM-GOV-R4-12` — state access scoped to PAs with a QL or privilege in that state
- `ATOM-GOV-M0825-03` — state-submitted data versus Commission-maintained data (denials, ineligibility periods)
- `ATOM-GOV-M0825-04` — the PA updates the address in the system, it propagates to states, the SQL follows up if concerned
- `ATOM-GOV-RFP-02` — the state-admin priority story
- `SIGNAL-the-sql-is-the-sole-eligibility-authority`
- `SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance`
