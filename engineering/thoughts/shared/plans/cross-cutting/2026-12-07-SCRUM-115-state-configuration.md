# Compact and State Configuration Implementation Plan

## Overview

The Commission and each state's administrator configure the compact: the Commission's fee, which states are members, live, and able to be a state of qualifying license; each state's privilege fee, what a PA must provide, its practice-requirements link, who gets its emails, and its contact for other states. Staff in member states and the Commission see every state's contact. It ships as two pull requests stacked on SCRUM-114 (#287): the API, then the client.

## Related

- **Spec**: S-01 in [`mvp-ticket-breakdown.md`](../../../../../product/backlog/mvp-ticket-breakdown.md); epic 7 in [`mvp-jira-tickets.md`](../../../../../product/backlog/mvp-jira-tickets.md)
- **Contract**: [SCRUM-114 plan](../api/2026-12-03-SCRUM-114-state-config-license-contract.md) §3, as amended 2026-12-07 to follow the frames
- **Designs**: Figma "PA Compact Parts Library", board block S: ST1 (PA Compact settings), ST1c (make a state live), ST2 (state settings), ST3 (state contacts). Handoff note: SCRUM-117 comment 12806, and Moe's Nov 30 comment (nav)
- **Flows**: [FLOW-03](../../../../../product/context/flows/03-payment-and-remote-state-issuance.md) (per-state proofs, fees in force), [FLOW-01](../../../../../product/context/flows/01-end-to-end-privilege-issuance.md) (choosing a state of qualifying license), [FLOW-07](../../../../../product/context/flows/07-domain-event-catalogue.md) (events)
- **Compact rules**: R3r §3.4(c)(3)–(6) (remote-state proofs), R3r §3.2 (privilege administration), Rule 6 (no Commission fee set yet)
- **Decisions**: D5 (state admin edits own state), Q-03 (member list), Q-05 (Commission fee $0 until set)
- Jira: SCRUM-115 (epic SCRUM-94). Blocked by SCRUM-114. Blocks SCRUM-117.
- ADRs: [ADR-0021](../../../../adrs/0021-state-standing-and-relationship-scoping.md) (a Commission user configures a state through `/commission/states/{st}`), [ADR-0009](../../../../adrs/0009-route-authorization-and-change-context.md)
- **Area**: cross-cutting (api, client, e2e)

## Decisions (agreed 2026-12-07)

1. **Stacked PRs.** #287 → A1 → A2 → A3 → B. PR A came to about 970 lines of production code, so it is split in three (agreed 2026-12-07): **A1** the schema, `fee_cents_in_force`, the public state list, and the seed; **A2** a state's settings and the contacts directory; **A3** the Commission's settings, fee, membership, and going live. **B** is the client and E2E, split again (Commission pages, then state pages and the directory) if it passes 600 lines.
2. **The Commission enters membership.** No membership data in a migration. The Commission sets a state's member-since date on its edit page, which makes it a member.
3. **Practice requirements: the URL now.** The document column is added (the contract's shape) but nothing writes it. The upload and a public download of a clean document are SCRUM-231, which also clears the document when a link is saved.
4. **"Can be a state of qualifying license" is built, and a state goes live only once it is one (changed 2026-12-14).** `states.can_be_sql` and `can_be_sql_note`, set by the Commission. The Commission's copy review of ST1 corrected the frames: a live state must both serve as a state of qualifying license and issue privileges (Moe on SCRUM-115). So `chk_states_live_requires_sql` holds `is_live` to `can_be_sql`, the note says why a state is not live yet, the make-live button shows only when the column says yes, and a live state cannot have `can_be_sql` cleared. Being live is enough for the application gate.
5. **The Commission's edit page is ST2 with the status box editable**: member since, and can be a state of qualifying license with its note. Moe is asked to draw it; the build uses the frames' words meanwhile.
6. **Follow the frames over the contract.** One administrator contact (name, email, phone) per state; three email lists; no report lists, no contact role, no Commission contact rows.

Defaults taken without a separate decision:

- **Saving a fee adds a row effective today** (`compact_today`). A second save the same day updates that row; history keeps the earlier amount. The form shows the amount in force today.
- **A live state stays a member.** The member-since date can change but not be cleared once live (the existing `chk_states_live_requires_member`).
- **Adding a member state.** ST1 lists member states only and draws no way to add one. ST1 gets an "Add a member state" select below the table, which opens that state's edit page. Included in the note to Moe.
- **Email lists are comma-separated** on the form and stored one `state_contacts` row per address. Saving replaces the state's rows for each purpose.
- **Events.** `state.configured` (settings, contacts, fee, or membership changed; aggregate the state), `state.went_live` (aggregate the state), and `compact.fee_set` (the Commission's fee; aggregate the fee row). All three are history only: nothing reacts to them yet.
- **One settings write per save.** `PUT` takes the whole form and changes only what differs; an unchanged save writes no history and no event.
- **Removed contacts are retired, not deleted (found while building).** A contact's history rows hold a foreign key to it, so `state_contacts` gains `retired_at`. Saving a list retires the addresses left out, and an address added again comes back. Notifications read only current contacts. Addresses are stored in lower case.
- **The fee may be left out (found while building).** A null `privilege_fee_cents` leaves the fee as it is, so the Commission can add a member before the state has set a fee. The state's form still marks it required.
- **The demo seed is in PR A.** The demo's live states must set `can_be_sql`, or the seed breaks the new check.

## Constitution Check

- **I:** one module per resource in each layer: `repo/state_settings.py`, `routes/state_settings.py`. Errors are `AppError`.
- **II:** every check runs in the API. A state admin passes `/states/{st}` only with `admin` in that state (ADR-0021 standing). The Commission uses `/commission`. Fees shown are `fee_cents_in_force`'s.
- **III:** 100% branch coverage. Tests go through the endpoints against Postgres.
- **IV:** no seed data in the migration. The demo seed (local tooling) sets the new columns for the live states.
- **V:** Playwright covers the Commission making a state live and a state admin saving settings, with an error path and an axe scan on every page.
- **VI:** every save writes history and one event in one transaction. Fee history is the `fees` rows plus `fees_history`. Going live is one-way.
- **VII:** the directory is `read_general` in `/states/{st}` and `compact_admin` in `/commission`; no PA or public route reaches it. Request bodies reject unknown fields; emails and URLs are validated.
- **X:** USWDS through react-uswds; every string through i18next; every new component has a story.
- **XI:** `data-model.md`, `notifications.md`, and `roles-and-permissions.md` are updated with the code. Docstrings on every public function.
- **XIII:** "today" for a fee is `compact_today`; `fee_cents_in_force` compares DATEs.
- **XIV:** additive migration; see Migration Notes.
- **XV:** PR A is about 550 lines of production code; PR B is measured when built.

## Current State Analysis

- `states` (`db-migrations/20261007_090000_data_model_shared_roots.sql:118`): membership, go-live, `practice_requirements_url`, four `*_requirement` columns. All 56 jurisdictions are created as non-members. History in `states_history`, keyed by `state_code`.
- `fees` (`20261007_100000_data_model_core_entities_a.sql:363`): versioned by `effective_from`, unique `NULLS NOT DISTINCT (state_code, fee_type, effective_from)`. NULL state is the Commission. `repo/fee.py` has no query.
- `state_contacts` (`20261027_110000_state_contacts.sql`): `applications`, `privileges`, `discipline` emails. Read by `repo/state_contact.py:contact_emails` for notifications.
- Nothing writes `states`, `fees`, or `state_contacts` except `seed/demo.py:437`.
- `GET /public/states` (`routes/catalogue.py:69`) returns code, name, member, live. The application page offers live states (`client/src/app/application/page.tsx:209`).
- The application gate `_require_state_is_active` (`routes/application.py:466`) checks member and live.
- A Commission user has no standing on `/states/{st}` (`permissions.py:119`, `tests/test_permissions.py:248`).
- The permission matrix already has `/states/{st}/settings` (`admin`), `/states/{st}/member-contacts` (`read_general`), and `/commission/settings`, `/commission/states/{st}` (`compact_admin`).
- `tests/record_guard.py` fails a commit that writes history without an event.
- Client: no staff pages. `lib/navigation.ts` has a Commission `/settings` entry with no page. Every staff user lands on a placeholder dashboard.
- The demo seed has `kansas.admin@demo.example` (`state_admin`, `admin` in KS) and makes KS, OK, MO, CO live.

## Desired End State

A Commission admin signs in, opens Settings (ST1), saves the Commission's fee, adds a member state, edits it, and makes it live through the confirm (ST1c). A Kansas admin opens Settings (ST2), changes the fee, the proofs, the link, the email lists, and the contact, and saves. Both see State contacts (ST3). A PA applying to join can pick only a live state that accepts applications to join. `just lint`, `just test-coverage`, `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm test:coverage`, and the Playwright suite pass.

## What We're NOT Doing

- Uploading a practice-requirements document, and serving it publicly (SCRUM-231).
- Report recipients and Commission recipients in the database (the reports ticket; `COMMISSION_OPS_EMAIL` stays).
- Showing fees to PAs or on public pages: epic 8's checkout reads `fee_cents_in_force`.
- The per-state attestation text for an `attestation` requirement: epic 8 adds it with the privilege request.
- Renewal and participation fees: no screen sets them (Q-05).
- Removing a state's membership.

## Phase 1: API (PR A)

### 1. Migration

**File**: `engineering/api/db-migrations/20261207_090000_state_configuration.sql`

```sql
-- Migration: state configuration
-- Created: 2026-12-07

-- A state goes live only once it can be a state of qualifying license.
ALTER TABLE states
    ADD COLUMN can_be_sql BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN can_be_sql_note TEXT CHECK (char_length(can_be_sql_note) <= 200),
    ADD COLUMN practice_requirements_document_id BIGINT REFERENCES documents (id),
    ADD CONSTRAINT chk_states_one_practice_requirements
        CHECK (practice_requirements_url IS NULL OR practice_requirements_document_id IS NULL);

UPDATE states SET can_be_sql = TRUE WHERE is_live;

ALTER TABLE states
    ADD CONSTRAINT chk_states_live_requires_sql CHECK (NOT is_live OR can_be_sql);

-- Each state's contact for other states, shown to staff in every member state.
ALTER TABLE state_contacts
    DROP CONSTRAINT chk_state_contacts_purpose,
    ADD CONSTRAINT chk_state_contacts_purpose
        CHECK (purpose IN ('applications', 'privileges', 'discipline', 'administrator')),
    ADD COLUMN name TEXT CHECK (char_length(name) <= 200),
    ADD COLUMN phone TEXT CHECK (char_length(phone) <= 40),
    ADD CONSTRAINT chk_state_contacts_administrator_named
        CHECK (purpose <> 'administrator' OR name IS NOT NULL);

CREATE UNIQUE INDEX uq_state_contacts_one_administrator
    ON state_contacts (state_code) WHERE purpose = 'administrator';
```

Existing live states would break `chk_states_sql_requires_live` only if the flag were set before going live; the default is FALSE, so no row violates it.

### 2. Models and fees

**Files**: `licensing_api/repo/state.py`, `repo/state_contact.py`, `repo/fee.py`

- `State` gains `can_be_sql: bool = False`, `can_be_sql_note: str | None`, `practice_requirements_document_id: int | None`.
- `ContactPurpose.ADMINISTRATOR`; `StateContact` gains `name`, `phone`.
- `fee.py`:

```python
class FeeNotSetError(Exception):
    """A state has no fee in force on the day asked for; a state has no default."""

async def fee_cents_in_force(session, *, state_code: str | None, fee_type: FeeType, on: date) -> int:
    """Cents in force on ``on``: the latest row on or before it. The Commission's is 0 with none."""

async def set_fee(session, ctx, *, state_code: str | None, fee_type: FeeType, amount_cents: int, today: date) -> Fee | None:
    """Make ``amount_cents`` the fee from ``today``. Returns the row written, or None if unchanged.
    A second change the same day updates that day's row; history keeps the earlier amount."""
```

### 3. Settings service

**File**: `licensing_api/repo/state_settings.py` (new)

```python
@dataclass(frozen=True)
class StateSettings:
    privilege_fee_cents: int | None
    jurisprudence_requirement: ProofRequirement
    supervision_agreement_requirement: ProofRequirement
    prescriptive_authority_requirement: ProofRequirement
    other_compliance_requirement: ProofRequirement
    practice_requirements_url: str | None
    contact_emails: dict[ContactPurpose, list[str]]   # applications, privileges, discipline
    administrator: AdministratorContact | None

async def read_state_settings(session, state_code, *, today) -> StateSettings
async def save_state_settings(session, ctx, state: State, settings: StateSettings, *, today) -> bool
async def save_membership(session, ctx, state: State, *, member_effective_on, can_be_sql, can_be_sql_note) -> bool
async def make_live(session, ctx, state: State) -> None
async def member_contacts(session) -> list[MemberContact]   # every member state, contact or None, by name
```

- `save_state_settings` writes the state's columns with one history row, sets the fee through `set_fee`, and replaces contact rows per purpose (history per row added or removed). It emits `state.configured` once if anything changed and returns whether it did.
- `save_membership` sets `is_member` with the date. Clearing the date, or `can_be_sql`, of a live state raises `ValueError`, which the route turns into 409.
- `make_live` requires a member that is not yet live and can be a state of qualifying license (409 `InvalidTransition` otherwise) and emits `state.went_live`.

### 4. Routes

**File**: `licensing_api/routes/state_settings.py` (new), registered in `routes/__init__.py` under `/states/{state_code}` and `/commission`.

| Method and path | Permission | Body / response |
|---|---|---|
| `GET /states/{st}/settings` | `admin` in `st` | `StateSettingsOut` (with `status`: member since, live, can be a state of qualifying license, note) |
| `PUT /states/{st}/settings` | `admin` in `st` | `StateSettingsIn` → `StateSettingsOut` |
| `GET /states/{st}/member-contacts` | `read_general` in `st` | `list[MemberContactOut]` |
| `GET /commission/settings` | `compact_admin` | Commission fee, and every state's row for ST1 (name, member since, live, can be a state of qualifying license, note) |
| `PUT /commission/fee` | `compact_admin` | `{amount_cents}` |
| `GET /commission/states/{st}` | `compact_admin` | `StateSettingsOut` |
| `PUT /commission/states/{st}` | `compact_admin` | `CommissionStateSettingsIn` (the state fields plus membership) |
| `POST /commission/states/{st}/go-live` | `compact_admin` | `StateSettingsOut` |
| `GET /commission/member-contacts` | `compact_admin` | `list[MemberContactOut]` |

- `StateSettingsIn`: `extra='forbid'`; `privilege_fee_cents` ≥ 0; each requirement a `ProofRequirement`; `practice_requirements_url` an `https` `HttpUrl` or null; each email list a list of `EmailStr`, at most 20; `administrator` all of name and email (phone optional) or null.
- An unknown state code is 404. A non-member's settings are 404 on `/states` (a state's staff belong to a member).
- `GET /commission/member-contacts` is the Commission's door to ST3 (ADR-0021: no standing in `/states`). Add its family to the `/commission/settings` row of the matrix.

### 5. The application gate and the public list

- `routes/catalogue.py:StateOut` gains `practice_requirements_url` (public configuration).

### 6. Events, docs, OpenAPI

- `EventType`: `STATE_CONFIGURED`, `STATE_WENT_LIVE`, `COMPACT_FEE_SET`; `test_events.py`, `test_event_catalogue.py` (history only), FLOW-07 rows.
- `data-model.md`: the new `states` columns, the `administrator` purpose with `name`/`phone`, one per state, its tier, and how `fees` is read and written.
- `notifications.md`: `administrator` contacts get no event email; the three events send none.
- `roles-and-permissions.md`: `/commission/member-contacts` in the Commission settings row.
- `just openapi`; `pnpm generate` in the client.

### Success Criteria

#### Automated Verification
- [ ] Local services running: `cd engineering/api && just infra`
- [ ] Tests pass with coverage: `cd engineering/api && just test-coverage`
- [ ] Lint, format, types: `cd engineering/api && just lint`
- [ ] OpenAPI is current: `tests/test_openapi.py`
- [ ] Markdown lint: `pre-commit run --files <changed docs>`

#### Manual Verification
- [ ] `just dev`, then as `kansas.admin@demo.example` `PUT /api/states/KS/settings` changes the fee and `GET` shows it; the same call for OK is 403.
- [ ] As a compact admin, `POST /api/commission/states/NE/go-live` on a non-member is 409; after `PUT` with a member-since date it succeeds, and a second call is 409.

**Implementation Note**: pause after Phase 1 for manual confirmation, then open PR A as a draft stacked on #287.

## Phase 2: Client and E2E (PR B)

### 1. Navigation

**File**: `client/src/lib/navigation.ts`

- Commission: Home, Settings (`/settings`, `compact_admin`), State contacts (`/contacts`).
- State: Home, Applications to review, Upload license records, PA records, Settings (`/settings`, `admin`), State contacts (`/contacts`), Your profile (as drawn; the links that have no page yet stay out until their tickets).

### 2. Pages

| Route | Frame | Who |
|---|---|---|
| `/settings` | ST1 for the Commission; ST2 for a state admin | `portalFor` picks the page |
| `/settings/state?code=NE` | ST2 with the status box editable (Commission) | compact admin; a query parameter because the export is static |
| `/contacts` | ST3 | Commission: `/commission/member-contacts`; state: `/states/{own}/member-contacts` |

- Components: `StateSettingsForm` (ST2's sections; `editableStatus` for the Commission), `StatesTable` (ST1's table with "Make {state} live"), `MemberContactsTable` (ST3), each with a story and a test. `ConfirmModal` for ST1c. Fees are entered in dollars and sent as cents.
- Every word from the frames: "PA Compact settings", "PA Compact Administrative Fee", "PA Compact fee per Compact Privilege", "Paid by the PA, with the state's fee, for every Compact Privilege.", "PA Compact keeps a record of earlier fees.", "Save fee", "States", "Every member state, and what PAs can do there. Making a state live can't be undone.", the column heads, "Make {state} live", "Make {state} live?", "PAs will be able to pick {state}. You can't undo this.", "Go back", "A live state is one PAs can pick. …", "{state} settings", "Status in PA Compact", "Fees", "Fee for a Compact Privilege in {state}", "What a PA must provide", the four questions and three answers, "Practice requirements", "Link to {state}'s practice requirements", "Who receives PA Compact's emails", the three list labels, "Contact for other states", "Save changes", "State contacts", "The licensing contact for every member state. …", "No contact added yet".
- The application page offers live states that accept applications to join.

### 3. Seed and E2E

- `seed/demo.py`: KS, OK, CO accept applications to join; MO is live but "Not yet: background check not in place" (shows both rows of ST1). An administrator contact for each live state.
- `e2e/tests/state-settings.spec.ts`: the Commission saves its fee, adds and edits a member, makes it live through the confirm; the Kansas admin saves settings, and a bad link shows the error summary. Every page visited is scanned.

### Success Criteria

#### Automated Verification
- [ ] `cd engineering/client && pnpm lint && pnpm exec tsc --noEmit && pnpm test:coverage && pnpm build`
- [ ] `cd engineering/e2e && pnpm test`

#### Manual Verification
- [ ] Pages match ST1, ST1c, ST2, ST3 at desktop and mobile widths
- [ ] Keyboard only: the confirm traps focus and "Go back" returns to the button

## Testing Strategy

### API (through the endpoints, real Postgres)
- A state admin saves and reads their settings; another state's is 403; a state user without `admin` is 403; a PA and an anonymous caller are 401/403 on both directories.
- Fee: a change adds a row effective today; the same day updates it with history; an unchanged save writes nothing; `fee_cents_in_force` on the day before a change returns the earlier amount; the Commission's with no row is 0; a state's with no row raises.
- Contacts: replacing a list removes and adds rows with history; duplicates in one list are collapsed; a second administrator is impossible.
- Membership and going live: non-member go-live is 409; going live twice is 409; clearing a live state's date or `can_be_sql` is 409; going live without `can_be_sql` is 409.
- Applying with a live state that does not accept applications is 409 `STATE_NOT_LIVE`.
- Each save emits exactly one event (`record_guard`).

### E2E
- Golden path for the Commission and a state admin, and the error path above.

## Security Impact Assessment

- **Data:** administrator name, work email, and phone: internal tier, shown only to state staff in member states and the Commission. Distribution-list addresses: internal, shown only to the state's admins and the Commission. No PA data.
- **Flows:** browser → API (`admin`/`compact_admin`/`read_general` with standing) → Postgres. No PA or public route returns contacts; `StateOut` gains only public configuration.
- **What could go wrong:** a state admin editing another state (standing check, tested); a wrong email list sending a state's notices elsewhere (history shows who changed it); a malicious practice-requirements link shown to PAs (https only, and only the state's own admin or the Commission can set it).

## Dates and Deadlines

A fee takes effect on `compact_today()`. `fee_cents_in_force` compares DATEs. Tests freeze the day and cover the day before and the day of a change.

## Migration Notes

Additive: three nullable or defaulted columns on `states` (56 rows), two nullable columns and a widened CHECK on `state_contacts` (a few rows), and a partial unique index on a small table. Compatible with the running release, which reads none of the new columns. No rewrite of a large table.

## Documentation Updates

`data-model.md`, `notifications.md`, `roles-and-permissions.md`, FLOW-07, the data model diagram if it lists `states` columns, and docstrings and JSDoc on every new function and component.

## References

- Jira: SCRUM-115; contract SCRUM-114 (#287)
- Similar implementation: `routes/profile.py:157` (PATCH with history and an event), `routes/document.py:199` (a `/states/{st}` write)
