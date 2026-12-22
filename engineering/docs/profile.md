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
| `POST /me/email-change` | `manage_own_record` | Asks to change the email, and a code is sent to the new address |
| `POST /me/email-change/confirm` | `manage_own_record` | Changes the email, given the code |

In the client, a PA opens "Your profile" (`/profile`) from the last item in
their menu or from their name in the header. It shows how they sign in, their
address and phone, and the details their state verified. They change their
address at `/profile/address`, their phone at `/profile/phone`, their email at
`/profile/email`, and their password at `/profile/password`. The password change
goes from the browser straight to Cognito, with the current password; the API is
not involved.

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
  verification stays on the record beside the new value. A state's staff see
  which of the three changed after the verification, and when; the others
  still show as verified.

## What a change records

Each save that changes something writes a history row for the practitioner (and
one for each other name added or removed), records the PA as who entered each
group that changed, and emits `practitioner.profile_changed`. Saving the values
the profile already has records nothing. The history keeps every earlier value,
including each earlier address. A state's staff see each change to the
address, phone, or email in the history on the PA's record
([eligibility-review.md](eligibility-review.md)).

## Changing the email

A PA has one email. It is where the Commission and states write to them and what they
sign in with, so a change sets both `practitioners.correspondence_email` and
`users.email`. `PATCH /me/profile` does not change it.

1. `POST /me/email-change` records a request in `email_change_requests` and emits
   `practitioner.email_change_requested`. A newer request cancels one still open. A PA
   may ask five times an hour, then gets `429 RATE_LIMITED`.
2. The Worker's `notifications.send_email_change_code` makes a six-digit code, stores
   its hash, and emails the code to the new address and a notice to the current one.
   The email's copy of the code is removed once the email is sent. When another account
   already has the new address, in the database or as a confirmed account in the PA pool,
   the Worker emails only that address, saying so, and sends no code. A PA pool account
   that was never confirmed does not count. The request stays open, so every code the PA
   enters gets the same `422 CODE_INVALID` as a wrong code for a free address. Neither
   route tells the PA whether an address has an account.
3. `POST /me/email-change/confirm` takes the code within 15 minutes of its sending. A
   wrong or expired code gets `422 CODE_INVALID`, and the fifth cancels the request.
   Each wrong code is saved before the reply, so the count holds.
4. With the right code, the API first changes the email of the PA's Cognito account,
   marked verified. It finds the account by its Cognito ID, which never changes, not by
   the old email. An account in the PA pool that has the new address and never confirmed
   it is deleted first, because the PA has now confirmed it with the code. If Cognito
   refuses the address, for example because an account confirmed it after the code was
   sent, the PA gets `409 USER_EXISTS`, nothing is saved, and they still sign in with the
   old email.
5. Then it changes both emails, writes the practitioner's history and a
   `user.email_changed` audit entry, and emits `practitioner.profile_changed` and
   `practitioner.email_changed`. When the new address is already the PA's sign-in email,
   Cognito is not called and only the correspondence email changes: no audit entry and no
   `practitioner.email_changed`.

The PA signs in with the new email from then on. The API finds a user by their Cognito
ID, not their email, so their session goes on working. If saving fails after Cognito has
changed, the PA signs in with the new email, and confirming again with the same code
completes the change.
