# Qualifying License Records Implementation Plan

## Overview

SCRUM-116 builds the license-record service that SCRUM-114 agreed: one function every license write goes through, whether state staff enter it (L-01) or a state uploads or sends it (L-02, epic 13). It finds or creates a license by state and number, links it to a PA on one exact match, classifies each change, and emits the license events. State `write` users reach it through two routes, and the PA's dashboard shows a license linked to them.

## Related

- **Spec**: L-01 in [`mvp-ticket-breakdown.md`](../../../../../product/backlog/mvp-ticket-breakdown.md); epic 7 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md)
- **Contract**: [SCRUM-114 plan](2026-12-03-SCRUM-114-state-config-license-contract.md) §2 (signatures, types, events); FLOW-02 "License records"
- **Designs**: none for entry. Moe's epic 7 handoff (SCRUM-117 comment 12806): "Your license entry form stays parked" until SCRUM-31 maps where the license number comes from; C4nf sends staff to "Upload license records" for a missing license.
- **Flows**: [FLOW-02](../../../../../product/context/flows/02-sql-eligibility-verification.md) (license records), [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md) (the three license events)
- **Compact rules**: Rule 4 §4.3(c)(11) (license data the state submits), §4.6(a) (a state's access to its own records); Rule 3 §3.4(a)(2) (a full and unrestricted license)
- Jira: SCRUM-116 (epic SCRUM-167). Blocked by SCRUM-114, SCRUM-104. Blocks SCRUM-117, SCRUM-126, SCRUM-148, SCRUM-226. SCRUM-116 comment 13015 asks for `engineering/docs/qualifying-licenses.md`.
- ADRs: [ADR-0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md) (a linked license forms `holds_license_in`), [ADR-0009](../../../../adrs/0009-route-authorization-and-change-context.md), [ADR-0005](../../../../adrs/) (history rows)
- **Area**: api (with regenerated client types)

## Decisions (proposed 2026-12-09)

1. **No entry screen.** The design parks the form, so this ticket ships the service and its routes. A screen follows once SCRUM-31 settles where the license number comes from.
2. **The kind of change is computed on read**, from each history row's `previous` and `updated` (`classify_license_change`), not stored. No migration.
3. **Two routes** under `/states/{state_code}/qualifying-licenses`, both requiring `write` in the path's state:
   - `PUT ''`: find or create by license number, with optional match keys. Answers the license, its computed status, whether this write created or linked it, and `link_conflict`.
   - `GET /{license_id}`: the license, its computed status, and its history, each entry labelled with its kinds. Another state's license is `404`. SCRUM-117's case view builds on it.
4. **The dashboard falls back to the PA's linked license.** Today it shows only the license an application links. With no such application, it shows the PA's newest linked license, so a license a state records before the PA applies appears.
5. **The demo seed keeps writing licenses directly**, since it sets fields the service does not (`terminated_on`, the verification stamp). `data-model.md` says every route, upload, and API write goes through the service.

## Constitution Check

- **I:** the service is in `repo/license_record.py` (no HTTP); routes in `routes/qualifying_license.py`; errors are `AppError`.
- **II:** matching, linking, and classification happen in the API. The route checks `write` in the path's state; the service trusts its caller.
- **III:** route tests end to end against Postgres; the service's rules tested through the route where a route reaches them, and directly for match cases the route cannot set up cheaply.
- **VI:** one history row per write, then the events, in the caller's transaction. An unchanged write records nothing.
- **VII:** linking opens the PA's record to the state, so it requires exactly one PA on keys that all agree, and never relinks.
- **XV:** two PRs, each under about 400 lines of production code.

## Current State

- `qualifying_licenses` exists with `(state_code, license_number)` unique, nullable `practitioner_id`, `source`, and the verification stamp; `qualifying_licenses_history` exists.
- `v_qualifying_license_status` computes the status on read (terminated, the state's non-active status, expired, encumbered, active).
- `EventType` has `qualifying_license.recorded`, `.status_changed`, and `.renewed` (SCRUM-114). `send_license_status_changed` emails on `.status_changed` and skips an unlinked license.
- Nothing writes a license except the demo seed. No route reads or writes one.
- The dashboard's `_get_qualifying_license_summary` reads only a license an application links.

## Desired End State

A state `write` user can record a license through the API and read it back with its history labelled; a license whose expiry moves later shows as a renewal; a license is not in effect the day after it expires, with no job; another state's user cannot read or change it. `just lint`, `just test-coverage`, and the client type check pass.

## What We're NOT Doing

- A staff entry form (decision 1), uploads and the ingestion API (epic 13), and holding a change for an active privilege (epic 13 decides before calling the service).
- Relinking a license linked to the wrong PA (SCRUM-226).
- The SQL's verify action, which stamps `verified_by`/`verified_at` (SCRUM-117).
- More than one licensing board per state (SCRUM-230).

## Phase 1: The service (PR A)

**File:** `engineering/api/licensing_api/repo/license_record.py` (new). The types and functions from the SCRUM-114 plan §2:

- `LicenseFields`, `MatchKeys`, `RecordedLicense`, `LicenseChange`.
- `find_practitioner(session, match) -> int | None`: NPI alone matches `practitioners.npi`; otherwise legal first and last name (trimmed, case-insensitive), date of birth, and `practitioner_ssn.ssn_last4` must all be given and all match. When both sets are given they must name the same PA. Several matches, none, or a disagreement is None.
- `record_license(session, ctx, *, state_code, fields, source, match=None, practitioner_id=None) -> RecordedLicense`: locks the existing row (`FOR UPDATE`), writes the fields and `source`, links as the contract says, writes one history row, then emits `.recorded` (created or first linked), `.status_changed` (state-reported status changed), `.renewed` (expiry later). Payloads carry `qualifying_license_id` and `practitioner_id`. An unchanged write records nothing.
- `classify_license_change(previous, updated) -> frozenset[LicenseChange]`.

**Docs:** `engineering/docs/qualifying-licenses.md` (new): what the service does and its rules, in plain language. `data-model.md`: every route, upload, and API write of a license goes through it.

**Tests:** `tests/test_license_record.py`: matching (NPI, identity keys, both agreeing and disagreeing, several matches, partial keys), linking and never relinking, the stamp kept, events per change, unchanged writes, classification of each kind.

## Phase 2: Routes and the dashboard (PR B)

**File:** `engineering/api/licensing_api/routes/qualifying_license.py` (new), registered under `/states/{state_code}`:

- `PUT /qualifying-licenses` (`write`): body `LicenseIn` (the fields and optional match keys; unknown fields forbidden), `source='manual'`. Answers `RecordedLicenseOut`: the license (`id` is its public ID), `status` from the view, `created`, `linked_by_this_write`, `link_conflict`, and `practitioner_id` (public ID) when linked.
- `GET /qualifying-licenses/{license_id}` (`write`): `LicenseDetailOut`, with `history` newest first: when, `changes` (kinds), and the fields that changed. Another state's license, or none, is `404`.

**File:** `routes/dashboard.py`: `_get_qualifying_license_summary` falls back to the PA's newest linked license.

**Docs:** permission matrix row in `roles-and-permissions.md`; `qualifying-licenses.md` names the routes. OpenAPI and `schema.d.ts` regenerated.

**Tests:** `tests/test_qualifying_license_routes.py`: create, update, renewal in history, status the day after expiry (as of a date), own state only (`403` for another state's path, `404` for another state's license), no `write` `403`, validation `422`. Dashboard: a linked license with no application shows.

## Security Impact Assessment

- **Data:** match keys (name, date of birth, SSN last four, NPI) are private tier. They are request fields only: never logged, stored, or put in an event. The full SSN is never a key.
- **Flows:** browser or tool → API (`write` in the path's state) → Postgres.
- **What could go wrong:** a wrong auto-link discloses a PA's record to a state. Mitigations: exactly one match on keys that all agree, never relink, and the link is visible on the case view before the SQL verifies. Residual: an NPI-only write can link a PA who entered a false NPI (SCRUM-226 corrects a wrong link).

## Dates and Deadlines

"Not in effect the day after expiry" is the status view's, evaluated as of `compact_today()`. The service adds no date arithmetic.

## Migration Notes

None.

## Verification

- `cd engineering/api && just lint && just test-coverage`
- `cd engineering/client && pnpm exec tsc --noEmit` (PR B)
- `pre-commit run --files <changed files>`
