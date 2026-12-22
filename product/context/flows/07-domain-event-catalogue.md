---
artifact: flow
flow-id: FLOW-07
title: Domain event catalogue (F-05 contract)
status: draft
authored-by: CTO (Kalish)
last-revised: 2026-12-17
sources:
  - product/context/research-corpus/sources/pa-draft-rules-2_3_5.md
  - product/context/research-corpus/sources/minutes-august-25-2025-rules-committee-amended-approved.md
rules-cited: [R5 §5.3(e), R5 §5.6(b), ML §8.C]
tickets: [F-04, F-05, F-11, F-13, U-03, L-03, L-05, L-06, P-02, P-03, A-01, A-02, A-04]
decisions: [D2, D7, D8, D15]
see-also: [FLOW-01, FLOW-02, FLOW-03, FLOW-04, FLOW-05, compactconnect-crosswalk §3.7]
atoms: [ATOM-GOV-ML-16, ATOM-GOV-R4-06, ATOM-GOV-R4-13, ATOM-GOV-R23-10, ATOM-GOV-M0209-03, ATOM-GOV-M0825-02, ATOM-GOV-M0825-04]
tensions: [TENSION-01-adverse-action-notification-breadth]
signals: [SIGNAL-the-system-does-the-heavy-lifting-for-states, SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance]
---

> **Needs review (2026-10-02, SCRUM-39).** This file cites one atom that quoted only part of an exchange in the Commission minutes. `ATOM-GOV-M0825-02` is replaced by `ATOM-GOV-M0825-04`, which adds counsel N. Kalfas's next turn: "allow the state to put in what they have". The adopted rules keep both routes: the state verifies and submits the "Primary residence address of record" (Rule 4.3(c)(6)), and PA changes are kept as history (Rule 4.3(e)(1)). The details are in `product/context/evidence/CHANGES-2026-10-01-adopted-rules.md`. Updated 2026-12-11 (SCRUM-241): citations whose lines still match the adopted text now point to the adopted-rule atoms. The others change when this flow is updated. Remove this note when the file is updated.

# FLOW-07 — Domain event catalogue

The producer writes the event in the same transaction as the change (transactional outbox, decision D2). Consumers are idempotent on `(event_id, handler)`. F-05 ships a test that every event type listed here has at least one test; adding an event means adding a row here.

## Events the pilot builds

| Event | Producer | Consumers |
|---|---|---|
| `practitioner.registered` | U-01 | notify PA (welcome) |
| `practitioner.profile_changed` | U-03 | history; propagate the change to every state where the PA has an application, QL, or privilege (`ATOM-GOV-M0825-02`); D-01 shows the history |
| `practitioner.email_change_requested` | U-03 | send the verification code to the new address (15-minute window), tell the old address (CompactConnect's pattern, crosswalk §3.2) |
| `practitioner.email_changed` | U-03 | change the PA's sign-in email in Cognito to the confirmed address |
| `application.submitted` | L-03 | notify PA, notify SQL ops |
| `application.info_requested` | L-05 | notify PA (link only, never the note) |
| `application.resubmitted` | L-03 | notify SQL ops; history keeps the note and the resubmission (D15) |
| `application.eligible` / `.denied` | L-05 | notify PA (denial carries the appeal text); notify Commission ops; metrics (time_to_decision) |
| `application.withdrawn` | L-06 (SQL staff, after 60 days) / PA | notify PA; SQL ops when the PA withdrew it |
| `application.eligibility_withdrawn` | L-06 | notify PA, and the ops contact of each RS where a privilege ended. The privileges end in the same transaction, not in a handler |
| `privilege.selected` | P-01 (the PA applies; one per state chosen, awaiting payment) | history only |
| `privilege.requested` | P-02 (on payment, one per request paid for) | notify RS ops |
| `privilege.withdrawn` | P-01 (the PA applies again to a state where a request awaits payment; the earlier request is withdrawn and its open checkout expired); L-06 (the SQL withdraws eligibility; one per request awaiting payment or a decision) | history only; on L-06 the PA, and each remote state where a privilege ended, get the email `application.eligibility_withdrawn` sends |
| `payment.paid` | P-02 (a checkout paid; the transaction is the aggregate) | notify PA receipt, one per payment: each fee, the total, the payment reference |
| `payment.initiated` / `.expired` | P-02 (a checkout started or expired; the transaction is the aggregate) | history only |
| `privilege.issued` / `.denied` | P-03 | notify PA; SQL ops; Commission ops; metrics (time_to_issue) |
| `privilege.deactivated` | A-01 / A-02 / L-06 | notify PA (with the state's note), issuing RS |
| `privilege.expiring` (60 / 30 / 7) | A-04 job | notify PA |
| `privilege.expired` | A-04 job | notify PA; history |
| `qualifying_license.recorded` | L-01 / L-02 (the license-record service: a license created, or first linked to a PA) | history only |
| `qualifying_license.status_changed` | L-01 / L-02 / A-01 (the state-reported status changed) | cascade privileges; notify PA, RS ops |
| `qualifying_license.renewed` | L-01 / L-02 (`expires_on` moved later) | history only; A-05 reads the license's expiry, not the event |
| `adverse_action.reported` / `.lifted` | A-02 | cascade; notify PA, all states with QL/privilege, Commission [R5 §5.6(b)]; metrics (reporting timeliness) |
| `sii.flagged` / `.closed` | A-02 | notify states with QL/privilege only — never the PA [ML §8.C] |
| `document.uploaded` / `.scanned` | F-12 | history only; D-01 lists documents |
| `state.configured` | S-01 (a state's settings, contacts, fee, or membership changed) | history only |
| `state.went_live` | S-01 (the Commission made a state live) | history only |
| `compact.fee_set` | S-01 (the Commission's fee per privilege changed) | history only |
| `user.invited` | F-04 (staff created) | Cognito creates the sign-in account and emails the temporary password; repeated, it re-sends the invitation until the user first signs in |
| `user.mfa_reset` | F-04 (authenticator reset) | Cognito removes the user's authenticator app, so the next sign-in asks for a new one |

Every producer above also writes a history row, except the `user.*` events, whose change is a security event recorded in `audit_log` with before and after; history is the consumer that makes the record "include all changes" (R5 §5.3(e)) and feeds the dashboard timelines (L-04, D-01), which are rendered from history rows, not from stored events.

The PA-facing emails this table produces are, in order of the PA's journey: welcome, application received, information requested (link only), eligible or denied (with appeal text), payment receipt, privilege issued or denied per state, deactivated, adverse action reported or lifted, expiring at 60 / 30 / 7 days, expired, email-change code (crosswalk §3.7). SII is never mentioned to the PA.

A declined card emits no event. `payment.declined` was retired on 2026-12-16 because Stripe Checkout reports no decline: the PA sees it on Stripe's page and tries again. An expired checkout emits `payment.expired`, which only history reads, so the PA is sent nothing (FLOW-03).

## Deferred events (§5.1)

Listed so the names are reserved and the producers know where they plug in. Two rows relate to capabilities SOW §2.1 now lists (redline response v2): `renewal.*` ("Renew privileges") and `payment.settled` / `.returned` (settlement status behind "Payment reconciliation and financial reporting"). Both stay deferred until the backlog is re-prioritised (`README.md`, "SOW alignment"). State data ingestion by upload or API (SOW §2.1, §3 Phase 2) has no event row of its own: it writes license records through the license-record service, so it emits the same `qualifying_license.*` events as a state entering a license by hand.

| Event | Returns with | Consumers |
|---|---|---|
| `case_message.posted` | case message thread (D15 fallback after usability round 2) | notify the other party (link only) |
| `renewal.requested` / `.eligible` / `.denied` | renewal flow (FLOW-04) | notify SQL ops / PA |
| `payment.settled` / `.returned` | ACH / settlement job (FLOW-03) | reports; gate issuance / deactivate |
| `user.deactivated` | staff user-management UI (U-02); deactivation at pilot is recorded in `audit_log` and emits no event | notify user |

## Runtime

- Production: the Worker (`python -m licensing_api.worker`) runs as an ECS service draining `domain_events`; scheduled jobs are EventBridge Scheduler → ECS run-task on the same image (decision D8).
- Local: Docker Compose runs the same Worker as a service, so a developer sees the email land in maildev. Tests drain `domain_events` by calling the dispatcher from test code; no setting switches the Worker inline (constitution Principle IV).
- A handler that throws is retried, then dead-lettered with an alarm; replaying an event is a no-op.

## Evidence

Atoms are in `product/context/evidence/atoms/`; signals and tensions beside them. Rule section references above resolve to these IDs.

- `ATOM-GOV-R4-13`, `ATOM-GOV-ML-16`, `ATOM-GOV-M0209-03` — recipients of `adverse_action.reported` (see `TENSION-01`)
- `ATOM-GOV-R23-10` — `privilege.expiring` at 60 days is the rule minimum
- `ATOM-GOV-R4-06` — why history rows are consumers of every change
- `ATOM-GOV-M0825-04` — why `practitioner.profile_changed` propagates to states rather than waiting for the SQL
- `SIGNAL-the-system-does-the-heavy-lifting-for-states`
- `SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance`
