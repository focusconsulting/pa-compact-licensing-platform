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
| `GET /states/{state_code}/applications/decided` | `read_general` | The applications the state found eligible or not eligible. Newest decision first |
| `GET /states/{state_code}/applications/{id}` | `read_private` | One application for review. A draft, or another state's application, is `404` |

Both lists are paged. Each row carries the application's age in days, counted
from the day the state received it. A row waiting on the PA also carries the
last day the state must have the answer and the days left until then
(Rule 3 §3.7(a)(1)). The API works these out, in the system's reference time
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
  the PA's reply and the files the PA uploaded between the request and the
  reply. A request has no table: it is read from the application's history.
- **An earlier decision.** When the same state found an earlier application
  from this PA not eligible, the dates of that application.
- **`may_review`.** Whether the caller may act on the application now: they
  hold `write` in the state and the application is submitted, not waiting on
  the PA.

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
   "Requests for information".

A state may ask as many times as it needs. It may ask only while it has the
application: one that is waiting on the PA, decided, or withdrawn is refused
with `409 INVALID_TRANSITION`. Asking does not extend the time the PA has. The
last day to answer stays 60 days after the state first received the
application (Rule 3 §3.7(a)(1)).
