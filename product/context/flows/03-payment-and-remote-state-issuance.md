---
artifact: flow
flow-id: FLOW-03
title: Payment and remote-state issuance (Phase 2)
status: draft
authored-by: CTO (Kalish)
last-revised: 2026-12-16
sources:
  - product/context/research-corpus/sources/pa-compact-model-legislation.md
  - product/context/research-corpus/sources/pa-compact-rule-2-and-3-drafts.md
  - product/context/research-corpus/sources/pa-draft-rules-2_3_5.md
  - product/context/research-corpus/sources/pa-compact-rfp-questions-responses.md
rules-cited: [ML §4.A.8, ML §4.A.11, R3r §3.4(c), R3r §3.4(d), R3r §3.5(a), R3r §3.6(b), R3r §3.7(a), R5 §5.3(d)]
tickets: [P-01, P-02, P-03, S-01, C-02]
decisions: [D2, D6, D9, D15]
open-questions: [Q-02, Q-02b, Q-02c, Q-05, Q-07]
see-also: [FLOW-01, FLOW-04, FLOW-06, compactconnect-crosswalk §3.6, §4.5]
atoms: [ATOM-GOV-ML-07, ATOM-GOV-R23-03, ATOM-GOV-R23-07, ATOM-GOV-R23-08, ATOM-GOV-R23-13, ATOM-GOV-R4-03, ATOM-GOV-RFP-05, ATOM-GOV-RFPQA-03]
signals: [SIGNAL-the-system-does-the-heavy-lifting-for-states, SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance]
---

> **Needs review (2026-10-01, SCRUM-39).** This file cites one atom that quoted draft rule text. That text changed when Rules 3 and 4 were adopted on 2026-04-06. `ATOM-GOV-R23-13` is replaced by `ATOM-GOV-R3-04`. The draft and adopted text are side by side in `product/context/evidence/CHANGES-2026-10-01-adopted-rules.md`. Added 2026-10-02 (SCRUM-39): `ATOM-GOV-R5-03` is replaced by `ATOM-GOV-R4-03`. The adopted Rule 4.3(d) adds "where applicable" after "shall verify and submit". See the change index. Updated 2026-12-11 (SCRUM-241): citations whose lines still match the adopted text now point to the adopted-rule atoms. The others change when this flow is updated. Remove this note when the file is updated.

# FLOW-03 — Payment and remote-state issuance

Phase 2 of FLOW-01 in detail. The PA applies to one or more remote states, pays state fee(s) plus the Commission fee, and each remote state issues or denies. The 72-hour issuance target is operational (RFP Q&A #46.1), not a system SLA; it is measured from the paid request reaching the remote state. The SOW no longer says this itself: the redline response v2 removed the sentence calling the 72-hour goal "not a system-level SLA" from §2.3, and §2.1 now has the PA "receive confirmation of timely privilege issuance". The RFP Q&A is the only source for the operational reading.

The PA-side steps are CompactConnect's purchase wizard step for step (crosswalk §3.6; captures `pa-privilege-step2-*.png` through `pa-privilege-step4-payment-summary.png`). Only the ending changes: CompactConnect says "purchased" and the privilege exists the moment payment clears; we say "sent to {states} for issuance" and the remote state issues from a queue (R3r §3.4(d)). The state-side queue and case view have no CompactConnect equivalent (crosswalk §4.5).

```mermaid
sequenceDiagram
    autonumber
    participant PA
    participant Web
    participant API
    participant DB
    participant Pay as Stripe
    participant Worker
    participant Email
    participant RS as Remote State staff

    PA->>Web: choose states [KS, OK] from the live-state grid (SQL and states with an active privilege greyed out)
    PA->>Web: per-state panel: fee, expiration (= QL expiry), each proof the state configured in S-01 as a checkbox-with-text or an upload (D9), practice-requirements link
    PA->>Web: privilege attestations, then acknowledge "if issued, expires on {QL expiry}" and "fees are non-refundable"
    Web->>API: POST /me/privilege-requests {states, attestations, proofs}
    API->>API: guard: participation=eligible, no 2-year bar, states live, not SQL, no active privilege there
    API->>DB: privilege_request(KS, pending_payment), privilege_request(OK, pending_payment)
    API->>API: fees = Σ state privilege fee + commission fee × N (+ card fee if Q-02 enables it)
    API-->>Web: order summary (server-computed): one line per state, "Administrative fee (× N)", total

    Web->>API: POST /me/payments/checkout {request_ids}
    API->>Pay: expire the requests' open Checkout Session, if any (409 if Stripe says it was paid)
    API->>DB: transaction(status=initiated, idempotency_key) + line items tagged by state, in one DB transaction with the call below
    API->>Pay: create Checkout Session(price_data per line, client_reference_id=transaction public_id)
    Pay-->>API: session id, url
    API->>DB: transaction.provider_ref = session id; commit
    API-->>Web: url
    Web->>Pay: PA's browser goes to Stripe's hosted page — card entered on Stripe, never touches us
    note over Pay: a declined card stays on Stripe's page; the PA tries another card, and no event is sent

    alt Paid
        Pay->>API: webhook checkout.session.completed (Stripe-Signature verified)
        API->>DB: transaction(status=paid), event payment.paid; requests→submitted, event privilege.requested ×2
        Pay-->>Web: return to the success page
        Worker->>Email: one PA receipt (each fee, total, payment reference), KS ops, OK ops
    else Not paid within the session's life
        Pay->>API: webhook checkout.session.expired
        API->>DB: transaction(status=expired) — requests stay pending_payment, nothing is sent
        note over API: PA can start again — unpaid requests are withdrawn by the 60-day rule (L-06), which skips a request in an initiated transaction
    end

    RS->>Web: queue for KS: request age vs 72h target (operational, not SLA)
    RS->>Web: case view: SQL verdict + date, license, attestations, uploaded proofs, payment status, PA contact details
    note over RS: no in-app request-info at pilot (D15) — a state with a question emails the PA from the contact details
    alt Issue
        RS->>API: POST /states/ks/privilege-requests/{id}/issue
        API->>API: guard: participation still eligible, transaction paid
        API->>DB: privilege(number=PA-KS-000123, issued_at, expiration=QL expiry snapshot on request), request→issued, event privilege.issued
        note over API,DB: the privilege row is KS's R5 §5.3(d) "verify and submit" (issue date, status, expiration, number)
        Worker->>Email: PA "issued", SQL FYI, Commission FYI
    else Deny
        RS->>API: POST .../deny {reason}
        API->>DB: request→denied, event privilege.denied
        Worker->>Email: PA "denied by KS" with reason
        note over API,Worker: fees are non-refundable [R3r §3.4(c)(4)] — no refund flow in MVP
    end

    PA->>Web: GET /me/transactions — what was paid, when, for which states (new — CompactConnect has no practitioner transaction list)
```

## Per-state proofs (S-01, Q-07)

CompactConnect's per-state panel has one configurable proof: "jurisprudence exam required?" with a link, accepted as a checkbox that opens the full text. Ours generalises it to the four things R3r §3.4(c)(3)–(6) let a remote state require: jurisprudence, supervision/collaborative agreement, prescriptive authority, other compliance. Each is configured per state as `none | attestation | proof_upload`; an attestation renders as CompactConnect's checkbox-with-modal (`pa-privilege-step2-attestation-modal.png`), an upload as the F-12 file field. "More info" is the state's practice-requirements URL. Which proofs each pilot state requires is Q-07.

SOW §2.1 now lists two state capabilities here. "Verify completion of jurisprudence exam requirements": the remote state does this when it reviews the attestation or uploaded proof on the case view before issuing; whether it records a separate per-proof verification, as the SQL does per field in FLOW-02, is open. "Upload state practice requirements": the flow carries a URL only; an upload is not drawn, and the practice-requirements editor is still on the deferred list (§5.1).

## Fees in force

The order summary prices each state at the fee in force on the day of checkout: the latest `fees` row on or before that day. With no row, the Commission's fee is $0, since Rule 6 has set none. A state has no such default: it cannot go live without a privilege fee in force, and a missing one is an error, never $0.

## Payment integration shape (Q-02b)

**Stripe Checkout**, card only: the API creates a Checkout Session and the PA's browser goes to Stripe's hosted page, so card data never reaches the system (SAQ A). Prices are inline `price_data`, one line per fee, from the `fees` row in force; a fee of $0 has no line. Stripe's page is not ours to make accessible; the Payment Element (a Stripe form inside our page) or our own form would change that, and the client and the adapter behind the `PaymentProvider` protocol, not the routes or tables. The decisions, and the one call to another service inside a request, are recorded in [ADR-0031](../../../engineering/adrs/0031-card-payments-through-stripe-checkout.md).

A PA cannot pay twice for one request: starting a checkout, or withdrawing a request, first expires the request's open session at Stripe.

## State financial view and reconciliation (SOW §2.1)

The redline response v2 moves "Payment reconciliation and financial reporting" out of the old "Out of Scope" list. The Commission portal list now has "Payment reconciliation and financial reporting to Member State administrators to verify payment for each privilege issued", and the state portal list has "Access state financial transactions". Neither is drawn above.

- The data is already written: every transaction carries line items tagged by state, and the case view shows payment status per request. What is missing is a state-side list of its own transactions and a per-privilege payment report (C-02).
- §7.4 is unchanged on the limit: Focus "will not be responsible for financial reconciliation or settlement". A report built on this flow shows what the processor approved by webhook, not settled funds. Showing settlement needs the settlement job below.
- §7.4 now also says the Commission bears all processor costs (vendor acquisition, setup, transaction, and ongoing fees). That is the background to Q-02 (card-fee pass-through to the PA).

## Deferred (§5.1): ACH and settlement

Card only at pilot. Stripe Checkout also takes US bank accounts (ACH Direct Debit), which settle after several business days: the session completes unpaid and Stripe later sends `checkout.session.async_payment_succeeded` or `.async_payment_failed`. That is incompatible with the 72-hour target unless remote states issue at risk. If the Commission requires bank payment (Q-02c), the request gains a `submitted_payment_pending` status, issuance is gated on settlement, and a `reconcile_transactions` job polls settlement state and emits `payment.settled` / `payment.returned`. The settlement job also returns on its own if the Commission asks for settlement status in C-02.

## Local development

Locally and in CI, `STRIPE_API_URL`, `STRIPE_SECRET_KEY`, and `STRIPE_WEBHOOK_SECRET` point at the Stripe mock in Docker Compose; the API runs the same code path as in production (constitution Principle IV). The mock serves a stub payment page that declines a total ending in `.99`, as Stripe does, with no event, and pays any other, posting a signed `checkout.session.completed`. Expiring a session posts `checkout.session.expired`. `just up-stripe` uses a Stripe sandbox and its test cards instead.

## Evidence

Atoms are in `product/context/evidence/atoms/`; signals and tensions beside them. Rule section references above resolve to these IDs.

- `ATOM-GOV-R23-07` — remote-state application; non-refundable state fee plus Commission administrative fee
- `ATOM-GOV-R23-08` — issuance on receipt of fees, information, and SQL verification; privilege data goes to the data system
- `ATOM-GOV-R23-03` — the Commission collects and remits fees (why line items are tagged by state)
- `ATOM-GOV-ML-07` — the 2-year bar guard on the request
- `ATOM-GOV-R23-13` — 60-day abandonment of an unpaid request
- `ATOM-GOV-R4-03` — what the remote state "verifies and submits" on issuance (issue date, status, expiration, privilege number); the privilege row is that submission
- `ATOM-GOV-RFP-05` — the 72-hour story (operational target, not an SLA)
- `ATOM-GOV-RFPQA-03` — the Commission selects the payment processor
- `SIGNAL-the-system-does-the-heavy-lifting-for-states`
- `SIGNAL-the-uniform-data-set-is-one-record-with-per-field-provenance` — the remote state's lane of the record
