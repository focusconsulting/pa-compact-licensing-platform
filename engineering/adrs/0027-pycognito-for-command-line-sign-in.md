---
category: architecture
status: proposed
date: 2026-12-09
---

# ADR-0027: pycognito for Command-Line Sign-in

## Status

Proposed

## Date

2026-12-09

## Context

SCRUM-105 adds a command-line tool that state and Commission
administrators use to create staff accounts, change their grants,
deactivate them, and reset their authenticator app. The tool calls the
staff routes, so the API decides what the operator may do and the audit
log names them. It needs the operator's own ID token, signed in with
their password and a TOTP code.

The deployed app client allows only `ALLOW_USER_SRP_AUTH` and
`ALLOW_REFRESH_TOKEN_AUTH` (ADR-0010). SRP proves the password to
Cognito without sending it. boto3 sends the requests but does not
compute SRP's values; the browser client uses `amazon-cognito-identity-js`
for that. Nothing in the API's dependencies computes SRP.

## Decision

The tool signs in with `AWSSRP` from
[pycognito](https://github.com/NabuCasa/pycognito), given the tool's own
boto3 client. The tool answers the `SOFTWARE_TOKEN_MFA` challenge itself
with boto3. Against the local Cognito mock, which cannot do SRP, it signs
in with `USER_PASSWORD_AUTH`, chosen by `COGNITO_AUTH_FLOW` as the
browser client's flow is.

pycognito is in a `cli` dependency group. `uv sync` installs it locally;
the API image installs neither it nor the tool.

## Pros and cons

### pycognito (chosen)

- Pro: computes SRP with a boto3 client we pass in, so the endpoint,
  region, and stubbing in tests are ours.
- Pro: Apache-2.0, maintained by Nabu Casa, which signs Home Assistant
  Cloud users in with it.
- Con: its latest release (2024.5.1) is from May 2024.
- Con: brings in `requests` and `envs`, which only the tool loads.
- Con: one more package to keep current, and to name for the
  Commission's consent (SOW §7.5).

### Allow password sign-in on the deployed app client

- Pro: no dependency; boto3 alone signs in.
- Con: sends passwords to Cognito, and lets any client do the same.
  Password sign-in was removed from deployed clients deliberately.

### A second app client for the tool, with password sign-in

- Con: the same exposure, through a client that exists only for the
  tool.

### Paste a token copied from the browser

- Pro: no sign-in code at all.
- Con: puts ID tokens in shell history and clipboards, and asks state
  administrators to use the browser's developer tools.

### Compute SRP ourselves

- Con: SRP's calculations are cryptographic code we would maintain and
  test with nothing to check them against.

## Consequences

- `pycognito` is in the API README's dependency table, marked as the
  staff tool's.
- The PR that adds it names it for the Commission's written consent.
- SRP is tested against stubbed Cognito responses; a real SRP sign-in is
  checked against staging, as the browser's is (ADR-0010).

## Related

- Constitution Principle I (new dependencies need an ADR) and the
  dependencies-and-licenses rule (SOW §7.5).
- [ADR-0010](0010-local-sign-in-uses-password-auth.md): password sign-in
  against the local mock.
- [ADR-0026](0026-totp-required-at-every-sign-in.md): TOTP at every
  sign-in.
- SCRUM-105.
