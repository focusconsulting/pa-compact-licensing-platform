# Eligibility review

A PA applies to join the compact through one state, their state of qualifying
license. That state's staff review the application and decide whether the PA is
eligible (Rule 3 §3.4(b)). The routes are in
[`licensing_api/routes/application_review.py`](../api/licensing_api/routes/application_review.py).

## What a state sees

A state reaches only the applications that name it, and only once the PA has
submitted them (Rule 4 §4.6(a)).

| Route | Needs | Returns |
|---|---|---|
| `GET /states/{state_code}/applications` | `read_general` | The applications the state has not decided: submitted, or waiting on the PA. Oldest first |
| `GET /states/{state_code}/applications/decided` | `read_general` | The applications the state found eligible or not eligible. Newest decision first |

Both lists are paged. Each row carries the application's age in days, counted
from the day the state received it. A row waiting on the PA also carries the
last day the state must have the answer and the days left until then
(Rule 3 §3.7(a)(1)). The API works these out, in the system's reference time
zone, so every user sees the same numbers.
