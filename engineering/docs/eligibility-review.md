# Eligibility review

A PA applies to join the compact through one state, their state of qualifying
license. That state's staff review the application and decide whether the PA is
eligible (Rule 3 §3.4(b)). The routes that read applications are in
[`licensing_api/routes/application_review.py`](../api/licensing_api/routes/application_review.py),
and the routes that act on one are in
[`application_review_actions.py`](../api/licensing_api/routes/application_review_actions.py).

## What a state sees

A state reaches only the applications that name it, and only once the PA has
submitted them (Rule 4 §4.6(a)).

| Route | Needs | Returns |
|---|---|---|
| `GET /states/{state_code}/applications` | `read_general` | The applications the state has not decided: submitted, or waiting on the PA. Oldest first |
| `GET /states/{state_code}/applications/decided` | `read_general` | The applications the state found eligible or not eligible, and those withdrawn before a decision. Newest first, by the day each was decided or withdrawn |
| `GET /states/{state_code}/applications/{id}` | `read_private` | One application for review. A draft, or another state's application, is `404` |

Both lists are paged. Each row carries the application's age in days, counted
from the day the state received it. A row waiting on the PA also carries the
last day the state must have the answer and the days left until then
(Rule 3 §3.7(a)(1)). Once that day has ended, the days left stay at 0 and
`is_incomplete` is true. The API works these out, in the system's reference time
zone, so every user sees the same numbers.

Reading one application shows the PA's date of birth and address, so each read
is written to the audit log as `participation_application.read`.

## One application

- **The license.** The number and expiration date the PA gave, beside the
  state's own record of a license with that number. `number_matches` and
  `expiry_matches` say whether they agree. The number is compared without
  surrounding spaces and in capitals, as
  [license records](qualifying-licenses.md) store it. `on_record` is null when
  the state has no such license. When the state's license with that number is
  already linked to a different PA, `on_record_belongs_to_another_pa` is true
  and neither the number nor the date counts as a match.
- **FSMB's licenses.** Under `license.fsmb`, the licenses this state's board
  reported to FSMB for the PA, each compared with the license the PA gave in
  the same way. Licenses other states issued are left out. `outcome` says
  whether FSMB had a report ([FSMB](fsmb.md#what-calls-fsmb)), and `fsmb` is
  null for a moment after the PA submits, until FSMB has been asked.
- **Personal information.** What the PA entered: legal name, date of birth,
  email, residence, other names, NCCPA certification number, and PA program.
- **Certification.** What NCCPA last answered about the certification number
  the PA gave: whether it found the PA, the certification status and dates,
  and `last_name_differs` when NCCPA's last name for the PA is not the one the
  PA entered. The Worker asks NCCPA after each submission
  ([NCCPA](nccpa.md#what-calls-nccpa)), so `certification` is null for a
  moment after the PA submits, and stays null for a PA who gave no number.
- **Statements.** Each statement the PA last agreed to, with the words they
  agreed to, and the name they typed to swear to the application.
- **Requests for information.** Each request the state made, newest first, with
  the name of who asked, the PA's reply, and the files the PA uploaded between
  the request and the reply. A request has no table: it is read from the application's history.
- **An earlier decision.** When the same state found an earlier application
  from this PA not eligible, the dates of that application.
- **`answer_by_if_asked`.** The last day the state must have the PA's answer if
  it asks for information: 60 days from the day the state received the
  application, however often it asks (Rule 3 §3.7(a)(1)). The page where staff
  write a request shows it before they send.
- **`may_review`.** Whether the caller may act on the application now: they
  hold `write` in the state and the application is submitted, not waiting on
  the PA.
- **`may_withdraw`.** Whether the caller may withdraw the application now: they
  hold `write` in the state, and the PA did not answer in time.
- **`may_find_eligible`.** Whether the decision may be eligible: the caller
  may review, and the state or FSMB has a license under the number the PA
  gave.
- **`denial_reasons`.** The reasons to choose from for a decision of not
  eligible. "Other" is left out, because staff give no words of their own with
  a decision.

## Asking the PA for more information

| Route | Needs | Does |
|---|---|---|
| `POST /states/{state_code}/applications/{id}/information-requests` | `write` | Sends the application back to the PA with a note. Returns `201` and the application as the lists show it |

A state may ask a PA for anything else it needs to decide (Rule 3 §3.4(a)(6)).
The request is a note of up to 4,000 characters.

1. Staff send the note. The application's status becomes `info_requested`, and
   the change is written to the application's history with the note.
2. The PA is emailed a link to their application. The email never carries the
   note, because the note may hold personal details.
3. The PA reads the note on their application, replies, and resubmits. The
   status returns to `submitted`, and the request appears with its reply under
   "Requests for information". The PA may upload one file with the reply. The
   application's `response_document` is the newest file they uploaded since
   the request, and a resubmission attaches only that file: any other document
   is refused with `404`, one still being scanned with
   `409 DOCUMENT_SCAN_NOT_FINISHED`, and one the scan did not find clean with
   `409 DOCUMENT_NOT_CLEAN`.

A state may ask as many times as it needs. It may ask only while it has the
application: one that is waiting on the PA, decided, or withdrawn is refused
with `409 INVALID_TRANSITION`. Asking does not extend the time the PA has. The
last day to answer stays 60 days after the state first received the
application (Rule 3 §3.7(a)(1)).

## Withdrawing an incomplete application

| Route | Needs | Does |
|---|---|---|
| `POST /states/{state_code}/applications/{id}/withdraw` | `write` | Withdraws an application the PA did not complete in time. Returns the application as the lists show it |

An application is incomplete when the state does not have everything it asked
for within 60 days of receiving the application, and the state may then
withdraw it (Rule 3 §3.7(a)(1)). Nothing withdraws it automatically.

1. The PA has all of the last day to answer. From the next day, in the
   system's reference time zone, the application is incomplete.
2. Staff withdraw it. The application moves to `withdrawn` and appears in the
   list of decided applications.
3. The PA is emailed that their application was incomplete and that they may
   apply again. The state gets no email about its own action.

Until staff withdraw it, the PA can still answer, even after the last day. The
application then returns to the state for review and is no longer incomplete.

The route refuses with `409 INVALID_TRANSITION` through the last day to answer,
and for an application that is not waiting on the PA.

## Recording the decision

| Route | Needs | Does |
|---|---|---|
| `POST /states/{state_code}/applications/{id}/decision` | `write` | Records eligible or not eligible. Returns the application as the lists show it |

The body is the decision, the day the background check was completed, the
reviewer's statement that they checked the license details and the
requirements, a reason when the decision is not eligible, and the IDs of any
documents the reviewer uploaded as proof. The system stores the day of the
background check and never its results (Rule 4 §4.2(g)).

A decision of **eligible**, in one transaction:

1. Links the PA's license to them. The state's own record of the license is
   used when it has one. Otherwise the license FSMB reported under the number
   the PA gave is written as the state's record.
2. Marks the license, and each group of the PA's profile fields, as verified by
   the state (Rule 4 §4.3(c)).
3. Makes the state the PA's state of qualifying license.
4. Moves the application to `eligible` and emits `application.eligible`, which
   emails the PA and the Commission.

A decision of **not eligible** stores the reason, moves the application to
`denied`, and emits `application.denied`. The PA's profile and license are left
as they were.

Either decision attaches the reviewer's documents to the application. Only the
state of qualifying license sees them; the PA does not.

| Refused with | When |
|---|---|
| `422` | The background check date is in the future, the statement is not ticked, a reason is missing or given with eligible, or the reason is not one of `denial_reasons` |
| `409 INVALID_TRANSITION` | The application is not submitted: it waits on the PA, or is already decided or withdrawn |
| `409 LICENSE_NOT_ON_RECORD` | Eligible, and neither the state nor FSMB has a license under the number the PA gave. Staff can enter the license first ([license records](qualifying-licenses.md)) |
| `409 LINKED_TO_ANOTHER_PA` | Eligible, and that license belongs to another PA |
| `404` | A document is not the caller's own upload for this state, or is already attached |
| `409 DOCUMENT_NOT_CLEAN` | A document's malware scan is not finished or did not find it clean |

A refused decision saves nothing.

## Withdrawing a PA's eligibility

Staff see this as "Rescind eligibility".

| Route | Needs | Does |
|---|---|---|
| `POST /states/{state_code}/applications/{id}/withdraw-eligibility` | `write` | Withdraws the eligibility of a PA the state found eligible. Returns the application as the lists show it, and `privilege_state_codes`, the states whose privileges ended |

A state that found a PA eligible withdraws that eligibility when the PA no
longer meets the requirements. Staff give a `reason`, up to 4,000 characters.

1. The application moves to `eligibility_withdrawn`.
2. Every active privilege the PA holds, in every state, is deactivated
   (Rule 3 §3.9(b)). Each privilege request that awaits payment or a state's
   decision is withdrawn, and fees the PA has paid for it are not refunded. Any
   checkout still open at Stripe for a request awaiting payment is ended first,
   so the PA cannot pay for a request that is withdrawn.
   All of this happens in the same transaction, so either all of it is saved
   or none of it.
3. The PA gets one email, which says they can appeal to the state. Each state
   whose privilege ended gets one too. A withdrawn request sends no email.

Only staff of the state that gave the reason can read it. The PA, the other
states, and the emails say that eligibility was withdrawn, not why.

An application that is not `eligible` is refused with `409 INVALID_TRANSITION`.
When the PA has paid in a checkout whose payment Stripe has not yet reported, the
rescission is refused with `409 CHECKOUT_ALREADY_PAID`; once the payment is
recorded, the request is submitted and staff can rescind again. When Stripe
cannot be reached to end a checkout, it is refused with
`503 PAYMENT_PROVIDER_UNAVAILABLE`. Nothing is saved in either case.

## A PA's record

| Route | Needs | Returns |
|---|---|---|
| `GET /states/{state_code}/practitioners/{id}` | `read_private` | One PA's record. A PA with no tie to the state is `404` |

The record is where staff see a PA after the decision. A state reaches a PA
who applied through it, sent it a privilege request, or holds a license there.
Each read is written to the audit log as `practitioner.read`.

- **The application.** The one the PA sent most recently, with the decision on
  it: who decided and when, the day the background check was completed, the
  license linked to the PA, or the reason they were found not eligible. It
  also carries the statements the PA agreed to. Only the state that decided
  sees the name of who decided.
- **The state's documents.** The files the state attached to its decision.
  Only the state that decided sees them; a state the PA asked for a privilege
  sees none.
- **Withdrawn eligibility.** When the state withdrew it, and the reason, which
  only that state sees. `may_withdraw_eligibility` says whether the reader may
  withdraw it now: the PA is eligible through their state, and they hold
  `write`.
- **Personal information.** As on the application, with `verified`: for each
  group of fields a state has verified (identity, residence, contact,
  education, certification), the state, when, and who last entered the
  fields. A PA's later change to their address, phone, or email keeps the
  state's verification.
- **History.** What happened to the application and to the PA's address,
  phone, and email, newest first, each row with the name of who did it. A
  state that did not decide the application sees the deciding state's staff
  as, for example, "Kansas staff":

  | `kind` | When |
  |---|---|
  | `application_submitted`, `application_resubmitted` | The PA sent the application, or answered a request for information |
  | `information_requested` | The state asked the PA for more |
  | `requirements_and_license_checked`, `background_check_recorded`, `decided_eligible` or `decided_not_eligible` | The state recorded its decision. The three are recorded together, so they share a time |
  | `application_withdrawn` | The PA withdrew their application |
  | `application_withdrawn_as_incomplete` | The state withdrew the application, because the PA did not answer in time |
  | `eligibility_withdrawn` | The PA's eligibility was withdrawn |
  | `email_sent` | An email about the application was sent to the PA. Its `done_by` is "PA Compact" |
  | `address_changed`, `phone_changed`, `email_changed` | The address, phone, or email was changed. Filling in an empty address or phone is not a change; setting the first correspondence email is, because until then the PA's email was their sign-in email |
