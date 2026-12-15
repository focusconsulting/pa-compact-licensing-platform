# The PA's profile

A PA's profile is their part of the uniform data set: the personal details the
compact requires for every PA (Rule 4 §4.3(c)(1)–(10)). The PA enters them, and
their state of qualifying license checks them when it finds the PA eligible. The
routes are in
[`licensing_api/routes/profile.py`](../api/licensing_api/routes/profile.py).

| Route | Needs | Does |
|---|---|---|
| `GET /me/profile` | `manage_own_record` | Returns the caller's profile |
| `PATCH /me/profile` | `manage_own_record` | Changes the fields sent and leaves the rest alone |

## The fields

The record keeps the fields in five groups. For each group it records who last
entered it and which state verified it, and when
([data model](data-model.md#field-groups)).

| Group | Fields the PA enters |
|---|---|
| Identity | Legal first, middle, and last name, suffix, other names, date of birth |
| Residence | Primary residence address, in the US |
| Contact | Phone number |
| Education | PA program and graduation year |
| Certification | NCCPA certification number, status, and expiration date |

The response's `email` is where the Commission and states write to the PA: the
correspondence email in the contact group when one is set, and otherwise the
email the PA signs in with.

The PA may also enter their NPI. It is not part of the uniform data set, belongs
to no group, and no state verifies it.

A phone number is stored as its 10 digits, however the PA wrote it. The legal
last name can be changed but not removed.

## After a state verifies the profile

`verified` in the response lists each field a state has verified, with the state,
the time, and `pa_can_change`.

- **The PA can no longer change** their names, date of birth, education, or NCCPA
  certification. A change returns `409 VERIFIED_BY_STATE`, naming the fields. To
  correct one, the PA asks the state. Filling in a verified field that is still
  empty is allowed, because a state's import can verify a group before every
  field in it is known.
- **The PA can still change** their address, phone, and email, because the PA is
  the one who reports those changes (Rule 4 §4.3(e)(1)–(2)). The state's
  verification stays on the record beside the new value.

## What a change records

Each save that changes something writes a history row for the practitioner (and
one for each other name added or removed), records the PA as who entered each
group that changed, and emits `practitioner.profile_changed`. Saving the values
the profile already has records nothing. The history keeps every earlier value,
including each earlier address.
