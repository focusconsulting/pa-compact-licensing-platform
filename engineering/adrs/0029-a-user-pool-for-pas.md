---
category: architecture
status: proposed
date: 2026-12-14
---

# ADR-0029: A User Pool for PAs

## Status

Proposed. Amends [ADR-0009](0009-route-authorization-and-change-context.md), point 3.

## Date

2026-12-14

## Context

Staff accounts are created by an administrator in one Cognito user pool, and
the API links each to a `users` row by email on its first sign-in
([ADR-0009](0009-route-authorization-and-change-context.md)). PAs must create
their own accounts, confirm their email, and set up an authenticator app, as
U-01 in `product/backlog/mvp-ticket-breakdown.md` sets out. FLOW-01
(`product/context/flows/01-end-to-end-privilege-issuance.md`, "How the PA gets
an account") makes the compact's eligibility rules the only check on who may
apply, so anyone may register. Creating an account and resetting a password
must not say whether an email already has an account.

A pool allows self-signup or it does not. Staff must never sign themselves
up, so PAs and staff cannot share a pool.

## Decision

1. **PAs sign in on a second user pool.** Self-signup is allowed where the
   environment's `pa_self_signup_enabled` is on. Both pools require an
   authenticator code at every sign-in.
2. **The pool decides the role.** The API checks each token against the pool
   that issued it. A PA-pool token belongs only to a `licensee`, and a
   staff-pool token never does. A mismatch gets `403 USER_NOT_FOUND`, the
   answer for an email with no account, so it does not say the email has an
   account in the other pool.
3. **A PA's first request creates their records**, in `get_current_user`,
   where a staff member's first request links theirs. In one transaction:
   a `licensee` user with the token's `sub`, an empty practitioner record
   with its history row, and `practitioner.registered`, which sends the
   welcome email. A staff-pool token with no user still gets `403`. This
   amends ADR-0009 point 3, under which a first request never created a
   user.
4. **The browser signs up with Cognito directly.** The password never
   reaches the API, and no request calls Cognito. When the email already has
   an account, the browser asks Cognito to send the confirmation code again,
   ignores the answer, and shows the same page as for a new account.
5. **Both pools answer an unknown email as they answer a wrong password or
   code** when someone signs in, resets a password, or confirms a code.
6. **The Commission resets a PA's authenticator** through the route it uses
   for staff, and the Worker removes the authenticator in the PA pool.

## Pros and cons

### A second pool (chosen)

- Good: staff can never sign themselves up, whatever the PA pool allows.
- Good: the pool in the token is a check the API makes on every request, so
  a PA-pool account cannot act as staff even if it has a staff email.
- Bad: the client, the API, the Worker, and the local Cognito each handle two
  pools.

### One pool, with an attribute marking staff

- Good: one pool to run.
- Bad: self-signup would be open on the pool staff sign in to, and the
  attribute, not the pool, would keep a self-registered account from being
  staff.

### Creating the PA's records from a registration route

- Good: the client calls it once, after confirming the email.
- Bad: a PA whose browser stopped before that call would have an account
  and no records. Creating them on the first request needs no extra call
  and cannot be skipped.

### Sending sign-up through the API

- Good: the API could hide whether an email is registered from anyone who
  calls it.
- Bad: the password would pass through the API, and a request would call
  Cognito. Anyone calling Cognito directly could still find out.

## Consequences

- Someone calling Cognito's sign-up directly can find out whether an email
  is registered. The firewall's sign-in rate limit, which counts both pools
  together, slows them.
- A staff member's email registered in the PA pool becomes a separate PA
  only if no user has that email in any letter case. Otherwise the sign-in
  is refused.
- A log metric counts first sign-ins, so a sudden rise in new accounts shows.
- Locally, Floci answers an unknown email with `UserNotFoundException`
  where Cognito does not, and accepts a sign-up on a pool closed to it. The
  client treats that answer like a successful one, and the closed pool is
  checked on a deployed environment.

## Related

- [ADR-0009](0009-route-authorization-and-change-context.md): how a request
  finds its user.
- [ADR-0026](0026-totp-required-at-every-sign-in.md): TOTP at every sign-in,
  for both pools.
- [ADR-0028](0028-floci-as-the-local-cognito.md): the local Cognito, which
  now has both pools.
- U-01 in `product/backlog/mvp-ticket-breakdown.md`; FLOW-01 Phase 0 and the
  `practitioner.registered` event in FLOW-07
  (`product/context/flows/07-domain-event-catalogue.md`).
