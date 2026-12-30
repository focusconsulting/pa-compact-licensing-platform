# Qualifying licenses

The state PA licenses a PA qualifies through. The issuing state is the authority
for each one (Rule 4 §4.3(c)(11)): its staff enter it, or its system uploads or
sends it. Every one of those writes goes through one function,
`record_license()` in `licensing_api/repo/license_record.py`, so a license is the
same whichever way it arrived.

## Recording a license

`record_license()` takes the state, the license's details (number, the status
the state reports and when it took effect, issue and expiry dates, and whether
it is full and unrestricted), how it arrived (`manual`, `upload`, or `api`), and
optionally who it belongs to. It runs in the caller's transaction, and the
caller checks that its user may write in that state.

- **Found by state and number.** A license is found by its state and license
  number, and created if there is none. The number is compared and stored
  without surrounding spaces and in capitals. `record_license()` never creates
  a PA.
- **Linked to one PA, or none.** A license is linked to a PA when the caller
  names them, or when the match keys identify exactly one: the NPI, or the legal
  first and last name, date of birth, and last four digits of the SSN, all four
  together. Names are compared without their surrounding spaces or capitals,
  and a key left blank counts as not given. When the NPI and the other four are
  all given, they must name the same PA. No match, more than one, only some of
  the four, or keys naming different PAs leave the license unlinked until a
  later write names the PA.
- **Never moved.** A linked license stays with its PA. A later write naming
  someone else changes nothing at all, logs a warning, and reports
  `link_conflict`.
- **The state's verification stays.** A write never sets or clears
  `verified_by` and `verified_at`; history shows what changed since.
- **Unchanged writes record nothing.** No history row and no event.

Linking matters because it lets the license's state read the PA's private
record (Rule 4 §4.6(a)). The NPI is entered by the PA and never checked, so the
state sees the link before it verifies the PA.

## Routes

Both need the `write` permission in the state in the path, and reach only that
state's licenses.

- `PUT /states/{state_code}/qualifying-licenses` records a license its staff
  entered (`source` `manual`). The body is the license's details and, optionally,
  `match`: the NPI, or the four identity keys. The answer is the license, and
  whether this write created it or linked it. A `match` naming a PA other than
  the one the license is linked to saves nothing and is
  `409 LINKED_TO_ANOTHER_PA`. A state that is not a member is `404`.
- Finding a PA eligible links their license to them and marks it verified
  ([eligibility review](eligibility-review.md#recording-the-decision)). When
  the state has no record of the license and FSMB reported it, the decision
  writes FSMB's license as the state's record (`source` `fsmb`).
- `GET /states/{state_code}/qualifying-licenses/{license_id}` returns the license
  and its history, newest first, each change labelled with its kinds and the
  fields it changed, including `practitioner_id` when it was linked. Another
  state's license is `404`.

## What a change records

Each change writes one row to `qualifying_licenses_history`, then these events:

| Event | When |
|---|---|
| `qualifying_license.recorded` | The license was created, or linked to a PA for the first time |
| `qualifying_license.status_changed` | The status the state reports changed |
| `qualifying_license.renewed` | The expiry date moved later |

`classify_license_change()` labels a history row with what kind of change it
was, from its old and new values:

| Kind | When |
|---|---|
| `renewal` | The expiry date moved later |
| `deactivation` | The reported status moved away from `active`, or the PA's termination was recorded |
| `reinstatement` | The reported status returned to `active` |
| `other` | Anything else, including a new license |

One change can be more than one kind, such as an expired license renewed and
made active again.

## Status

Whether a license is in effect is worked out when it is read
by the database view `v_qualifying_license_status`
(`licensing_api/repo/status.py`), so a license
is no longer in effect the day after it expires with no job to change it.
