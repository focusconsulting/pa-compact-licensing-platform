# Withdraw an Incomplete Application and Rescind Eligibility Implementation Plan

## Overview

Staff in a PA's state of qualifying license get two actions. They can withdraw an application whose PA did not send what the state asked for within 60 days, and they can rescind the eligibility of a PA the state approved, which ends every privilege in the same transaction. Nothing happens automatically.

## Related

- **Spec**: L-06 in [`mvp-ticket-breakdown.md`](../../../../../product/backlog/mvp-ticket-breakdown.md); epic 7 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md). Both still describe an automatic job; Phase 5 corrects them.
- **Flows**: [FLOW-02](../../../../../product/context/flows/02-sql-eligibility-verification.md), [FLOW-05](../../../../../product/context/flows/05-adverse-action-cascade.md), [FLOW-06](../../../../../product/context/flows/06-state-machines.md), [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md)
- **Compact rules**: Rule 3 §3.7(a)(1) (60 days), Rule 3 §3.9 (withdrawal of eligibility, appeal), ML §4.C (nothing reactivates a privilege)
- **Commission decision**: question log item 35, "No automatic withdrawal. The SQL may manually withdraw an application it considers abandoned."
- **Evidence**: `ATOM-GOV-R23-13`, `ATOM-GOV-R3-06`
- **Designs**: Figma "PA Compact Parts Library", board block C. C3w `5520:2`, C4w `5513:26472`, C5w `5513:26605`, C6w `5513:26678`, C6wx `5539:978`, C6b `3543:39221`, C6bw `4948:9632`, C6bx `4948:9858`, B16 `4942:8851`, B17 `4993:13089`, B-n5 `4942:8870`, B-n6 `4993:13108`
- **Jira**: SCRUM-118. Related: SCRUM-121, SCRUM-122 (privilege requests), SCRUM-222 (removes the PA's own withdraw), SCRUM-257 (unpaid requests)
- **ADRs**: [0006](../../../../adrs/0006-reference-time-zone-and-dates.md), [0009](../../../../adrs/0009-route-authorization-and-change-context.md), [0012](../../../../adrs/0012-outbox-dispatcher.md), [0013](../../../../adrs/0013-generated-api-client-and-mocks.md), [0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md). No new ADR.
- **Area**: cross-cutting (api, client, e2e, docs)

## Decisions (agreed 2026-12-17)

1. The 60 days run from the day the state received the application, with no minimum time to reply. A state that first asks on day 61 can withdraw that day. This is raised with the Commission.
2. Rescinding also withdraws the PA's privilege requests still in progress, in the same transaction, with no refund.
3. The rescission email says the PA can appeal to the state under its law and rules.
4. Only the state that wrote the reason sees it. The PA and other states see that eligibility was rescinded.
5. Withdrawn applications, whoever withdrew them, are in the decided list as "Withdrawn", dated by the withdrawal.
6. People read "rescind". Code, API, and database names keep `eligibility_withdrawn`.
7. Rescinding sends the rescission emails only, not a second email for each privilege.
8. Each privilege request withdrawn this way gets an event and no email.
9. A payment that completes just after a rescission is left to the payment work (SCRUM-121, SCRUM-257).
10. The withdrawn request on the PA's dashboard (D6w) is left to SCRUM-122.
11. The function that withdraws open requests is built here, beside `deactivate_privileges`.
12. Both actions need `write` in the application's state. The PA can still reply after day 60, until staff withdraw. "Incomplete" is worked out from the date and is not a status. The decision form stays hidden while the application waits on the PA, though C4w draws it. A state is not emailed about its own withdrawal.

## Where the designs or code left a choice (agreed 2026-12-17)

| # | Open point | Decision |
|---|---|---|
| A | C6bx draws the alert only for a PA who held no privileges | When privileges ended: "The PA Compact Commission emailed {name}. {name}'s Compact Privileges in {states} were terminated." It does not say the states were emailed, because a state that has named no contact gets no email |
| B | C6bw and C6bx use the PA's first name in places | The full name throughout, as the pages already built do, because the API returns one name |
| C | No design for a PA's record when the PA withdrew | "{name} withdrew their application for PA Compact eligibility on {date}.", then C6wx's line about applying again |
| D | The remote state's email has no design | Today's wording, with "rescinded" for "withdrew" |
| E | An expired privilege still has administrator status `active`, so the cascade includes it | Kept: it becomes inactive and its state is emailed |
| F | Longest reason | 4,000 characters, as for a request for information |
| G | The end-to-end test changes the PA it acts on | Two new demo PAs: one past 60 days, and one eligible with a privilege and open requests |

## Constitution Check

- **II**: the API decides whether the deadline passed, who may act, and what each state may read. The client shows `is_incomplete`, `may_withdraw`, and `may_withdraw_eligibility` as given. Another state's application is `404`.
- **III, V**: route tests against Postgres for every branch. One Playwright spec covers both actions and a refused one, with accessibility scans.
- **VI**: each action is one transaction that writes rows, history, and events. Emails stay in the Worker. One new event type, added to FLOW-07.
- **VII**: request models reject unknown fields; the reason is trimmed, required, and limited.
- **X**: USWDS components already in use; every string in i18next.
- **XIII**: the deadline uses `get_resubmit_by_date` and `get_compact_today`.
- **XV**: five stacked pull requests, each under 600 lines of production code.

## Current State Analysis

- `APPLICATION_TRANSITIONS` already allows `info_requested → withdrawn` and `eligible → eligibility_withdrawn`. The columns, checks, history, events, and email handlers exist. No staff route performs either change.
- `submitted → withdrawn` is also allowed, for the PA's own withdraw. The staff route must therefore check for `info_requested` itself.
- `deactivate_privileges` (`repo/cascade.py`) ends privileges with history and events. Nothing changes a privilege request's status.
- `send_application_withdrawn` emails the PA and the state whoever withdrew. `send_eligibility_withdrawn` emails the PA and each remote state, and `send_privilege_deactivated` would email them all again.
- `days_left` goes below zero after the deadline, and the queue would show a negative number.
- The decided list leaves out `withdrawn` and sorts by `decided_at`, which is empty for a withdrawn application.
- The PA's dashboard already shows a state's withdrawal as B-n5 draws it. For rescinded eligibility it shows the original decision date.
- `GET /practitioners/{id}` is readable by any related state, so the reason needs the check `documents` already has (`is_deciding_state`).
- Public verification needs no change. A PA who held a privilege stays findable, with the privilege inactive.
- Stephen Jordan's open #349 and #353 change the record and case files used here. Whichever merges second resolves the conflicts by merging `main` in.

## Desired End State

On day 61, Kansas staff see an unanswered application as "Incomplete", withdraw it, and find it in the decided list. The PA gets one email. From an eligible PA's record, they rescind eligibility with a reason: every privilege is inactive, every open request is withdrawn, the PA and each state with a privilege get one email each, and only Kansas sees the reason.

## What We're NOT Doing

- Withdrawing anything automatically, or reminding the PA before day 60.
- Unpaid privilege requests (SCRUM-257), removing the PA's own withdraw (SCRUM-222), payment handling (SCRUM-121), or the request card on the dashboard (SCRUM-122).
- Undoing a withdrawal or a rescission.

## Implementation Approach

API before client for each action, so each client part builds on generated types. Branches stack in order from `main`:

| Phase | Branch |
|---|---|
| 1 | `feature/SCRUM-118-withdraw-application` |
| 2 | `feature/SCRUM-118-withdraw-application-pages` |
| 3 | `feature/SCRUM-118-rescind-eligibility` |
| 4 | `feature/SCRUM-118-rescind-eligibility-pages` |
| 5 | `feature/SCRUM-118-e2e-and-docs` |

Docs under `engineering/docs/` change in the phase that changes the behavior. Phase 5 corrects `product/`.

## Phase 1: API, withdraw an application

### Changes Required

**`engineering/api/licensing_api/information_request.py`**: `is_past_resubmit_by_date(opened_at, today, time_zone) -> bool`, true from the day after the last day.

**`engineering/api/licensing_api/routes/application_review_actions.py`**: `POST /{application_id}/withdraw`, `write`, no body, returns `Data[ApplicationRowOut]`.

- Locks the row with `find_application_in_state(..., for_update=True)`.
- `409 INVALID_TRANSITION` unless the status is `info_requested` and the deadline has passed. `details` says which.
- `move_application_to_status(..., WITHDRAWN, APPLICATION_WITHDRAWN, withdrawn_at=now)`.

**`engineering/api/licensing_api/routes/application_review.py`**

- `ApplicationRowOut`: add `is_incomplete` and `withdrawn_at`; `days_left` stops at 0.
- `ApplicationCaseOut`: add `may_withdraw` (caller has `write` and the application is incomplete).
- `InformationRequestOut`: add `asked_by` (a name) and `asked_by_caller`, from the history row's `changed_by`.
- `/decided`: include `withdrawn`, and sort by `coalesce(withdrawn_at, decided_at)`.

**`engineering/api/licensing_api/repo/user.py`**: move `_get_state_staff_user_ids` here from `routes/dashboard.py`, so the dashboard, the record, and the email decide "a state did this" the same way.

**`engineering/api/licensing_api/repo/practitioner_record.py`, `routes/practitioner.py`**: new history kind `application_withdrawn_as_incomplete` for a withdrawal by state staff; `RecordApplicationOut` gains `withdrawn_at` and `withdrawn_by_state`.

**`engineering/api/licensing_api/notifications/applications.py`**: when the event's `actor_user_id` is state staff, send only the PA's email, from a new template `application_withdrawn_incomplete` (B16). A PA's own withdrawal keeps today's two emails. Add the template to `preview.py` and the snapshots.

**Docs**: `eligibility-review.md`, `notifications.md`.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/api && just lint`
- [x] `cd engineering/api && just test-coverage`
- [x] `cd engineering/api && just openapi`, then `cd engineering/client && pnpm generate && pnpm exec tsc --noEmit`

#### Manual Verification

- [x] The email in maildev matches B16.

---

## Phase 2: Client, withdraw an application

### Changes Required

- **`components/StatusTag.tsx`, `lib/status.ts`, `i18n/en/status.json`**: an "Incomplete" label for staff.
- **`app/applications/page.tsx`** (C3w): an incomplete row shows "Incomplete" without "You asked on", and "0 (ended {date})".
- **`app/applications/case/CaseView.tsx`, `CaseSections.tsx`** (C4w): the Incomplete tag. Under the unanswered request, "{name} hasn't replied.", the explanation, and a "Withdraw application" link styled as a button when `may_withdraw`. Each request says "You asked on {date}" or "{colleague} asked on {date}".
- **`app/applications/case/withdraw/page.tsx`** (C5w, new): the confirmation, built like `case/request/page.tsx`. It says the caller can't withdraw when `may_withdraw` is false, and keeps the page with an error when the API refuses.
- **`lib/reviewNotice.ts`, `app/applications/page.tsx`** (C6w): a `withdrawn` notice with a link to the record.
- **`app/applications/decided/page.tsx`**: the date is `withdrawn_at`, or else `decided_at`.
- **`app/practitioners/record/`** (C6wx): the summary lines for a withdrawal by the state or by the PA, "No decision was recorded. The application was withdrawn first.", and the new history label.
- **`i18n/en/review.json`**: the request hint says the state can withdraw the application after {date}, not that it is withdrawn.
- Stories for each new state, and screenshots on `pr-screenshots/SCRUM-118`.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit`
- [x] `cd engineering/client && pnpm test:coverage`
- [x] `cd engineering/client && pnpm build`

#### Manual Verification

- [ ] Each page matches its frame, by keyboard as well as mouse.

---

## Phase 3: API, rescind eligibility

### Changes Required

**`engineering/api/licensing_api/repo/domain_event.py`**: `PRIVILEGE_WITHDRAWN = 'privilege.withdrawn'`, with no handler. The name follows SCRUM-121's other request events. FLOW-07 gains its row in this pull request.

**`engineering/api/licensing_api/repo/cascade.py`**: `withdraw_open_privilege_requests(session, ctx, *, practitioner_id, withdrawn_at) -> list[PrivilegeRequest]`. Locks requests in `OPEN_REQUEST_STATUSES` in ID order, the order SCRUM-121's webhook uses, then moves each to `withdrawn` with SCRUM-121's `move_privilege_request_to_status`, in the caller's transaction. That function's transitions gain `submitted` to `withdrawn`. Builds on SCRUM-121's checkout branch (#361).

**`engineering/api/licensing_api/repo/eligibility_withdrawal.py`** (new)

- `withdraw_eligibility(session, ctx, application, reason)`: moves the application to `eligibility_withdrawn`, deactivates every privilege, and withdraws the open requests. It passes no `note` to `deactivate_privileges`, because other states can read it.
- `find_eligible_application(session, practitioner_id, *, for_update=False)`: the check SCRUM-122 uses before it starts a privilege application. Code that creates, pays for, or issues a privilege locks this row first, so it cannot run at the same time as a rescission.

**`engineering/api/licensing_api/routes/application_review_actions.py`**: `POST /{application_id}/withdraw-eligibility`, `write`, body `{reason}`. Returns the application row and `privilege_state_codes`, the states whose privileges ended. `409 INVALID_TRANSITION` unless `eligible`.

**`engineering/api/licensing_api/routes/practitioner.py`**: `eligibility_withdrawn_at`; `eligibility_withdrawal_reason`, null unless the reader's state decided the application; `may_withdraw_eligibility`.

**`engineering/api/licensing_api/routes/dashboard.py`**: `eligibility_withdrawn_at`, never the reason.

**`engineering/api/licensing_api/notifications/`**: B17's wording with the appeal sentence; "rescinded" in the remote state's email; `send_privilege_deactivated` sends nothing when the reason is `eligibility_withdrawn`.

**Docs**: `eligibility-review.md`, `notifications.md`, `platform-contract.md` (the two new functions and the lock), `data-model.md`.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/api && just lint`
- [x] `cd engineering/api && just test-coverage`
- [x] `cd engineering/api && just openapi`, then `cd engineering/client && pnpm generate && pnpm exec tsc --noEmit`

#### Manual Verification

- [x] Rescinding a demo PA with a privilege sends one email to the PA and one to the remote state.

---

## Phase 4: Client, rescind eligibility

### Changes Required

- **`app/practitioners/record/page.tsx`** (C6b): an outline "Rescind eligibility" link under the summary when `may_withdraw_eligibility`.
- **`app/practitioners/record/rescind/page.tsx`** (C6bw, new): the confirmation and the required reason, with the error summary the request form uses.
- **`app/practitioners/record/`** (C6bx): the "Rescission recorded" alert, kept in session storage under its own key so the queue page does not take it; the summary, with the reason only when the API gives one; "{state} reviewed these requirements on {date}."; the history label.
- **`app/dashboard/PaDashboard.tsx`** (B-n6): the date eligibility was rescinded, the two bullets, and the history line.
- **`i18n/en/{status,review,application}.json`**: "Eligibility rescinded" wherever people read "Eligibility withdrawn".
- Stories and screenshots, as in Phase 2.

### Success Criteria

#### Automated Verification

- [x] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit`
- [x] `cd engineering/client && pnpm test:coverage`
- [x] `cd engineering/client && pnpm build`

#### Manual Verification

- [ ] Kansas staff see the reason. Staff of another related state, and the PA, do not.

---

## Phase 5: End to end, demo data, and product docs

### Changes Required

- **`engineering/api/seed/demo.py`, `engineering/docs/demo.md`, `engineering/mocks/cognito/users.json`**: the two demo PAs in G above, and `kansas.reviewer`, a Kansas staff login only these tests use, because a sign-in code works once and `kansas.staff` already signs in to two other tests.
- **`engineering/e2e/tests/withdraw-and-rescind.spec.ts`** (new): staff withdraw an incomplete application; an application still within its 60 days offers no withdrawal; staff submit a rescission without a reason and are told to enter one; staff rescind and the PA's dashboard shows it. Each page is scanned for WCAG 2.1 AA.
- **`product/context/flows/`**: FLOW-01 and FLOW-02 (no job), FLOW-05 (deactivated, not cancelled; requests withdrawn), FLOW-06 (staff withdraw by hand; `withdrawn` in place of `abandoned` for a request), FLOW-07 (who emits `application.withdrawn`).
- **`product/backlog/`**: L-06 in both files.

### Success Criteria

#### Automated Verification

- [x] The e2e suite passes against `just up` with the demo seed
- [x] `cd engineering/api && just lint && just test-coverage`
- [x] `pre-commit run --files <changed files>`

#### Manual Verification

- [x] Both flows walked through in the browser from a fresh demo seed.

---

## Testing Strategy

### API tests, through the endpoints

- Withdraw: day 60 is `409` and day 61 succeeds; `submitted` on day 61 is `409`; a second withdrawal is `409`; another state's application is `404`; a caller without `write` is `403`; a reply that arrives first makes the withdrawal `409`.
- Nothing withdraws an application left past day 61.
- Rescind: privileges in two states, an inactive one left alone, one request in each open status, and decided requests left alone; a PA with none of these; a blank reason is `422`; not `eligible` is `409`.
- Rescind is all or nothing: a failure while requests are withdrawn leaves the application eligible and the privileges active.
- The reason: present for the deciding state, null for a related state, and absent from the dashboard, the emails, the privileges, and the event payloads.
- Emails: who is sent one for each kind of withdrawal, and exactly one per recipient for a rescission.
- The decided list orders withdrawn and decided applications together, in both directions.

## Security Impact Assessment

- **Data**: the rescission reason is staff's free text about a PA, in the States and Commission tier. It may describe discipline.
- **Where it goes**: the request body, `participation_applications.eligibility_withdrawal_reason`, that table's history, and the deciding state's view of the record.
- **Protection**: `write` to create it; `read_private` in the deciding state to read it, with an audit entry. It is never in an event, an email, a privilege's note, a log line, or the PA's dashboard.
- **What could go wrong**: staff enter background check results, which the system must not hold. The hint tells them not to; the system cannot detect it. A later route that returns the whole application could expose the reason, so the tests above check each reader.

## Dates and Deadlines

The last day is `get_resubmit_by_date(opened_at)`, and it is inclusive. Tests freeze time on the last day and the day after, at midnight in the reference time zone, across the November clock change. The rule counts calendar days, so weekends and holidays do not move it.

## Migration Notes

Not applicable. Every column and check exists.

## Documentation Updates

Listed in each phase. The OpenAPI document and client types are regenerated in Phases 1 and 3.

## Performance Considerations

None. Each action touches one PA's rows. The decided list's new sort order is computed over one state's applications.

## Open with others

- **The Commission**: should a PA have a minimum time to reply when a state asks late in the 60 days?
- **Bryan Bassett (SCRUM-121, SCRUM-122)**: reuse `withdraw_open_privilege_requests` and `find_eligible_application`, and handle a payment that completes after a rescission.

Neither blocks this work.

## References

- Original issue: SCRUM-118
- Similar implementation: `engineering/api/licensing_api/routes/application_review_actions.py` (`request_information`), `engineering/client/src/app/applications/case/request/page.tsx`
- Previous plan: [SCRUM-117](2026-12-14-SCRUM-117-eligibility-review.md)
