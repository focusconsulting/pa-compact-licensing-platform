---
category: architecture
status: proposed
date: 2026-12-14
---

# ADR-0030: Idle Sign-out by Token Lifetime

## Status

Proposed.

## Date

2026-12-14

## Context

U-01 in `product/backlog/mvp-ticket-breakdown.md` asks that a session end
after 10 minutes without input, with a 30-second warning, and that a request
after 10 idle minutes be refused. The SCRUM-102 wireframe IS1 draws the warning
on any signed-in page, for PAs and staff alike. WCAG 2.1 success criterion
2.2.1 asks that a person can extend such a limit at least ten times.

The API checks a Cognito ID token's signature and expiry on every request and
keeps no session of its own. The browser's Cognito library renews an expired
token with the refresh token whenever the client asks for the session, and the
client asks before every API request, including requests a page makes on a
timer, such as the document scan poll.

## Decision

1. **ID and access tokens last 10 minutes** on both pools' web clients, and
   refresh tokens 12 hours: the longest an active session lasts before the
   person signs in again.
2. **The client renews a session only while the person is active.** Pointer,
   key, and scroll input is recorded, at most once a second, in the
   browser's storage, which every tab shares. Before each API request, the
   client checks it and does not renew the session of someone idle for 10
   minutes, so a page that polls cannot keep a session alive.
3. **At 9 minutes 30 seconds idle the page asks "Are you still there?"**, with
   one button, "Stay signed in", which counts as input and can be used any
   number of times. At 10 minutes the client signs out and goes to the
   sign-in page the person used, which says why.
4. **Signing out revokes the refresh token** in Cognito (token revocation is
   on for both clients).
5. **Idle time is measured against the clock**, so a computer that sleeps past
   10 minutes is signed out when it wakes, and the first input after the limit
   signs out rather than counting.
6. **The API's existing expiry check is the rule.** A request after 10 idle
   minutes carries an expired token and gets `401`, whatever the client did.

## Pros and cons

### Token lifetime (chosen)

- Good: no session table, no write on every request, and no migration.
- Good: the API's check is the one it already makes.
- Bad: a copied refresh token can still renew a session until it is revoked
  or 12 hours old.

### A server-side activity record

- Good: the API could refuse a request after 10 idle minutes even with a
  fresh token.
- Bad: a write on every request and a migration, for the same guarantee the
  token's expiry already gives the API.

### Cognito's own session limit

- Bad: Cognito ends a session after a fixed time, not after time without
  input, and has no warning.

## Consequences

- An active person's browser renews its tokens every 10 minutes instead of
  every 60: one Cognito call per person per 10 minutes.
- A refresh token that was copied and not revoked, because revocation failed
  at sign-out, works for at most 12 hours.
- Where the browser blocks storage, as in some private windows, each tab
  keeps its own idle time and the API client renews as before. The tab still
  signs out at 10 minutes.

## Related

- [ADR-0029](0029-a-user-pool-for-pas.md): the PA user pool.
- [ADR-0026](0026-totp-required-at-every-sign-in.md): TOTP at every sign-in.
- U-01 in `product/backlog/mvp-ticket-breakdown.md`.
