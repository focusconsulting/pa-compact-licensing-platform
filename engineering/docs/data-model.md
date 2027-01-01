# Data Model

The PA Compact Data System's relational data model: every table, what each column means, the rule that requires it, and who may see it.

- Conventions: [ADR-0005](../adrs/0005-data-model-conventions.md)
- Dates and the reference time zone: [ADR-0006](../adrs/0006-reference-time-zone-and-dates.md)
- SSN storage: [ADR-0007](../adrs/0007-ssn-storage.md)
- Expungement and append-only history: [ADR-0008](../adrs/0008-expungement-and-append-only-history.md)
- Who may see and change what: [Roles and Permissions](roles-and-permissions.md)

Rule citations are to the Commission's adopted Rules 3 and 4 and to the compact's model legislation (ML).

## Confidentiality tiers

| Tier | Who may see it |
|---|---|
| Public | Anyone, through public verification (Rule 4 §4.5(b)) |
| Private | The PA themselves, and state and Commission staff with a relationship to the PA (`read_private`) |
| States and Commission | State and Commission staff only; never the PA or the public (ML §8.C) |
| Restricted | The full SSN: `read_ssn`, every read audited (ADR-0007) |
| Internal | System bookkeeping, not shown to users |

Every table also has the audit columns `created_at`, `created_by`, `updated_at`, `updated_by` (ADR-0005), not repeated below, with these exceptions: a `<table>_history` table has `changed_at` and `changed_by` instead, and `domain_events`, `domain_event_deliveries`, `job_runs`, and `audit_log` have their own timestamp columns. Every foreign key except those audit columns is indexed.

## Diagram

Every table, column, and foreign key, as the migrations build them: [data-model-diagram.md](data-model-diagram.md).

## Shared roots

Every feature depends on these tables, so a change to one is reviewed as a change to every feature.

### `users`

A person who can sign in, or the system user that workers and jobs write as. Tier: internal, except `email` and names, which are private.

| Column | Type | Meaning |
|---|---|---|
| `id` | BIGSERIAL | Internal key |
| `email` | TEXT, unique | Sign-in address |
| `public_id` | UUID, unique, NULL | The Cognito `sub`; NULL until first sign-in (ADR-0003) |
| `given_name`, `family_name` | TEXT | From Cognito |
| `role` | TEXT, CHECK | `licensee`, `state_staff`, `state_admin`, `compact_admin`, `admin` (see [Roles and Permissions](roles-and-permissions.md)) |
| `state_code` | CHAR(2), FK `states`, NULL | The staff member's state. Required for `state_staff` and `state_admin`; NULL for `admin` and `compact_admin`; NULL for `licensee`, because a PA signs up before designating a state |
| `is_active` | BOOLEAN | An inactive user can still sign in, but the API refuses every request they make (`403 USER_INACTIVE`) |
| `permissions` | JSONB object | Per-state grants, e.g. `{"KS": ["write", "read_private"]}` (D5; see [Roles and Permissions](roles-and-permissions.md#grants)) |

The system user is `system@pa-compact.invalid`: inactive, no `public_id`, its own creator.

### `compact_settings`

One row (`id = 1`) of compact-wide configuration. Tier: internal.

| Column | Type | Meaning |
|---|---|---|
| `time_zone` | TEXT | The reference time zone for every date (ADR-0006); default `America/New_York` |

A platform root. The Commission's fees live in `fees`, as rows with no state.

### `states`

Every US jurisdiction: the 50 states, DC, and five territories. Membership and go-live are configuration. Tier: public.

| Column | Type | Meaning |
|---|---|---|
| `code` | CHAR(2), PK | USPS code |
| `name` | TEXT, unique | |
| `is_member` | BOOLEAN | A participating state |
| `member_effective_on` | DATE, NULL | When membership took effect |
| `is_live` | BOOLEAN | PAs can join the compact with a license from it and pick it for a privilege. Only a member that can be a state of qualifying license can be live, and going live cannot be undone |
| `can_be_qualifying_license_state` | BOOLEAN | The state is ready to be a state of qualifying license, which it must be before it goes live. Set by the Commission |
| `can_be_qualifying_license_state_note` | TEXT, NULL | Why the state cannot be one yet, such as "Background check not in place" |
| `practice_requirements_url` | TEXT, NULL | Shown to PAs choosing states |
| `practice_requirements_document_id` | FK `documents`, NULL | The state's current practice-requirements document, in place of a URL: at most one of the two is set |
| `jurisprudence_requirement`, `supervision_agreement_requirement`, `prescriptive_authority_requirement`, `other_compliance_requirement` | TEXT, CHECK | `none`, `attestation`, or `proof_upload`: what the state requires before issuing (Rule 3 §3.4(c)(3)–(6)) |

Configuration changes are kept in `states_history`, keyed by `state_code` (states have no numeric id), and events and audit rows about a state use `aggregate_key` / `entity_key`. A state's practice-requirements document is a `documents` row with `owner_type = 'state'` and `owner_key` set to the code.

When a state requires an attestation, the PA accepts that state's own statement for it: an [`attestations`](#attestations) row with the state's `state_code` and a code naming the requirement and the state, such as `jurisprudence_ks`. Each state needs its own code because a statement is identified by its code and version.

### `state_contacts`

The mailboxes a state wants notifications sent to, and its contact for other member states. Changes are kept in `state_contacts_history`. Tier: internal; the `administrator` contact is also shown to staff in every member state and the Commission.

| Column | Type | Meaning |
|---|---|---|
| `state_code` | FK `states` | |
| `purpose` | TEXT CHECK | `applications` (as state of qualifying license), `privileges` (as remote state), `discipline` (adverse actions and SII), or `administrator` (the contact for other states, who gets no notifications) |
| `email` | TEXT | Unique per state, purpose, and address |
| `name`, `phone` | TEXT, NULL | The administrator contact's name and phone; an administrator must have a name |
| `retired_at` | TIMESTAMPTZ, NULL | When the state removed the contact. A removed contact is retired rather than deleted, since its history refers to it |

A state has at most one current `administrator`. A state with no current contact for a purpose gets no email for it.

### Lookup tables

Lists whose values the Commission decides, so a decision is a data change, not a code change. Each has `code` (PK), `label`, `sort_order`, and `is_active`; inactive values stay so old rows keep their meaning. Tier: public.

| Table | Values |
|---|---|
| `ref_sex` | Empty until the Commission decides the values |
| `ref_adverse_action_types` | The examples in ML §2.A: license denial, censure, revocation, suspension, probation, monitoring, practice restriction, other |
| `ref_npdb_categories` | Empty until the Commission decides the categories |
| `ref_denial_reasons` | Eligibility reasons from ML §4.A(1)–(8) and privilege reasons from Rule 3 §3.4(c)–(d); `applies_to` is `eligibility` or `privilege`. These are defaults until the Commission confirms them |

The `conviction` denial reason names a category, not a record; whether naming it is allowed under ML §8.B.4 is a question the Commission has not yet answered.

### `audit_log`

A staff read of private data or a security event, such as a permission change; changes to records are in history, not here. Append-only (ADR-0008); written with `audit_log.write_audit_entry` ([platform contract](platform-contract.md)). Tier: internal; readable by `compact_admin` and `admin`.

| Column | Type | Meaning |
|---|---|---|
| `occurred_at` | TIMESTAMPTZ | |
| `actor_user_id` | BIGINT, FK `users`, NULL | NULL only for actions with no user |
| `action` | TEXT | e.g. `ssn.revealed` |
| `entity_type`, `entity_id`, `entity_key` | TEXT, BIGINT, TEXT | What the action touched: `entity_id` for a numeric id, `entity_key` for a text key such as a state code; never both |
| `before`, `after` | JSONB, NULL | Changed values; never an SSN or an expunged value |
| `reason` | TEXT, NULL | Why, where the action requires one (an SSN reveal) |
| `request_id` | TEXT, NULL | Correlates with logs |

### `domain_events` and `domain_event_deliveries`

The transactional outbox: an event is written in the same transaction as the change it describes, and the worker delivers it to handlers. The two tables are a work queue: the worker claims undelivered `(event, handler)` pairs, retries failures, and dead-letters an event that keeps failing. Events are written with `emit_event` ([platform contract](platform-contract.md)). Tier: internal.

`domain_events`: `event_id` (UUID, unique), `type` (one of `EventType` in `licensing_api/repo/domain_event.py`), `aggregate_type` with exactly one of `aggregate_id` (numeric) or `aggregate_key` (text, e.g. a state code), `payload` (JSONB, **IDs only, never PII**), `actor_user_id`, `request_id`, `occurred_at`.

`domain_event_deliveries`: one row per `(event_id, handler)`, with `attempts`, `last_error`, `handled_at`, and `dead_lettered_at`. Handlers are idempotent on this key.

`handler` is a name registered with the handler, `<owning module>.<what it does>` in lower snake case, e.g. `notifications.send_privilege_issued`. It is never derived from the Python import path: renaming a module would change the key, and the worker would handle events again. A handler keeps its name for as long as its delivery rows exist.

### `job_runs`

One row per run of a scheduled job: `job` (its name in `licensing_api/jobs.py`), `started_at`, and `finished_at` with `outcome` (`succeeded` or `failed`) and `error`, set together when it ends. A run whose task died first keeps a NULL outcome. Tier: internal.

### `notifications`

An email the worker sends with `send_pending_notifications` (`licensing_api/notifications/sender.py`). Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `public_id` | UUID | |
| `template` | TEXT | Template name |
| `recipient_user_id`, `recipient_email` | FK `users` NULL, TEXT | The address is copied at write time (Rule 3 §3.5(b): "the e-mail address currently on-file") |
| `context` | JSONB | Template values |
| `idempotency_key` | TEXT, unique | A repeated request sends once |
| `status` | TEXT, CHECK | `pending`, `sent`, `failed`; `sent_at` is set exactly when `sent` |
| `attempts`, `last_error`, `next_attempt_at` | INTEGER, TEXT, TIMESTAMPTZ | A failed send is retried at `next_attempt_at`; the fifth failure marks it `failed` ([ADR-0014](../adrs/0014-email-templates-and-smtp.md)) |

### `email_change_requests`

A PA's request to change their email, confirmed with a code sent to the new address ([profile](profile.md#changing-the-email)). Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `public_id` | UUID | Mixed into the code's hash |
| `user_id` | FK `users` | The PA who asked |
| `new_email` | TEXT | The address the PA wants |
| `code_hash`, `code_expires_at` | TEXT, TIMESTAMPTZ, NULL | Set when the Worker emails the code; the code itself is not kept here |
| `failed_attempts` | SMALLINT | Wrong or expired codes entered; the fifth cancels the request |
| `confirmed_at`, `cancelled_at` | TIMESTAMPTZ, NULL | At most one is set. A request with neither is open, and a user has at most one open |

There is no history table: the row is working state, like a queued email, and the change it leads to is in `practitioners_history` and, for the sign-in email, a `user.email_changed` audit entry.

## Core entities

Every entity table has a `public_id` UUID for use outside the API, and a `<table>_history` table (ADR-0005). Two helpers in the migrations keep new tables consistent: `add_audit_columns_trigger(table)` and `create_history_table(table)`.

### `practitioners`

A PA's uniform data set (Rule 4 §4.3(c)), held by the Commission and written by several parties: the PA enters it and the state of qualifying license verifies it. Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `user_id` | FK `users`, unique | The PA's sign-in |
| `current_qualifying_license_state_code` | FK `states`, NULL | Set when an application becomes eligible |
| `legal_first_name`, `legal_middle_name`, `legal_last_name`, `name_suffix` | TEXT | §4.3(c)(1) |
| `sex_code` | FK `ref_sex`, NULL | §4.3(c)(3); the values wait on the Commission |
| `date_of_birth` | DATE | §4.3(c)(4) |
| `residence_*` (line1, line2, city, region, postal code, country code) | TEXT | Primary residence of record, §4.3(c)(6) |
| `phone`, `correspondence_email` | TEXT | §4.3(c)(7)–(8) |
| `pa_program_name`, `pa_program_graduation_year` | TEXT, SMALLINT | §4.3(c)(9) |
| `nccpa_certification_number`, `_status`, `_expires_on` | TEXT, TEXT, DATE | §4.3(c)(10) |
| `npi` | TEXT, NULL | Not in the adopted uniform data set; optional, never verified |
| `fsmb_fid` | CHAR(9), NULL | The ID FSMB gives a person, saved the first time a search for the PA finds exactly one match |
| `<group>_entered_by`, `<group>_verified_by_state`, `<group>_verified_at` | FK `users`, FK `states`, TIMESTAMPTZ | Provenance for each group: `identity`, `residence`, `contact`, `education`, `certification`. A state and a time are set together or not at all. [Field groups](#field-groups) lists each group's fields |

The address and email change logs (§4.3(e)(1)–(2)) are read from `practitioners_history`.

#### Field groups

The uniform data set the PA enters (Rule 4 §4.3(c)(1)–(10)) is stamped in five groups. `<group>_entered_by` is the last user who wrote the group: the PA, or staff entering on their behalf.

| Group | Fields | Rule 4 §4.3(c) |
|---|---|---|
| `identity` | `legal_first_name`, `legal_middle_name`, `legal_last_name`, `name_suffix`, `practitioner_other_names` rows, `sex_code`, `date_of_birth`, `practitioner_ssn` | (1)–(5) |
| `residence` | `residence_line1`, `residence_line2`, `residence_city`, `residence_region`, `residence_postal_code`, `residence_country_code` | (6) |
| `contact` | `phone`, `correspondence_email` | (7)–(8) |
| `education` | `pa_program_name`, `pa_program_graduation_year` | (9) |
| `certification` | `nccpa_certification_number`, `nccpa_certification_status`, `nccpa_certification_expires_on` | (10) |

`users.email` is the sign-in, not part of the data set. `correspondence_email` is, and email goes to it when it is set ([notifications](notifications.md)).

### `practitioner_other_names`

Other names a PA has used, previously or currently (Rule 4 §4.3(c)(2)), covered by the `identity` group. Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id` | FK | |
| `first_name`, `middle_name`, `last_name`, `name_suffix` | TEXT | `last_name` is required |
| `removed_at` | TIMESTAMPTZ, NULL | The PA stopped listing it. Rows are never deleted, so their history keeps pointing at them |

Changes are kept in `practitioner_other_names_history`. `PATCH /me/profile` replaces the list: a name no longer listed is removed, a new one added, and one listed again left alone.

### `practitioner_ssn`

One SSN per practitioner, encrypted by the application (ADR-0007). Tier: restricted. No history table: changes are audited without the value.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id` | FK, unique | |
| `ssn_ciphertext` | BYTEA | AES-256-GCM, nonce prepended |
| `ssn_key_version` | SMALLINT | Which key encrypted it |
| `ssn_lookup_hash` | BYTEA, unique | Keyed HMAC; a second account with the same SSN is rejected |
| `ssn_last4` | CHAR(4) | Four digits, shown to staff with `read_private` |

### `documents`

A file in object storage owned by one record. `created_by` is the uploader. Tier: follows its owner.

| Column | Type | Meaning |
|---|---|---|
| `owner_type`, `owner_id`, `owner_key` | TEXT CHECK, BIGINT, TEXT | `practitioner`, `participation_application`, `privilege_request`, `adverse_action`, `sii_report`, `ingestion_batch` with `owner_id`; `state` with `owner_key` (the code). No foreign key. All three are NULL while a file is uploaded ahead of its owner, e.g. an adverse action whose only evidence is the order |
| `uploaded_in_state` | FK `states`, NULL | The state staff uploaded it for, from the route; NULL for a PA's upload. Scopes it until it is attached |
| `kind` | TEXT | What it proves; free text until the Commission settles the list of document kinds |
| `storage_key` | TEXT, unique | S3 (RustFS locally) object key |
| `file_name`, `content_type`, `size_bytes` | | |
| `scan_status` | TEXT CHECK | `pending`, `clean`, `infected`, `error`; only `clean` may be downloaded |
| `scanned_at` | TIMESTAMPTZ, NULL | When the malware scan's result was recorded |
| `scan_checked_at` | TIMESTAMPTZ, NULL | When the Worker last looked for a result; it looks again 5 seconds later |
| `scanned_version_id` | TEXT, NULL | The object version the result belongs to. An upload link can be used again until it expires, making a new version; downloads serve this one only |

The object key is `documents/<public_id>`, never a name the uploader typed. Uploads, scan results, and attachment to an owner are kept in `documents_history`; a document is attached once and never moves (Rule 4 §4.3(e)(4)).

### `qualifying_licenses`

A state PA license, authored by the issuing state (Rule 4 §4.3(c)(11)). Tier: the state holding it is public (Rule 4 §4.5(b)); the rest is private.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id` | FK, NULL | NULL until linked; an uploaded license may arrive first |
| `state_code`, `license_number` | FK `states`, TEXT | Unique together. This assumes one PA licensing board per state issues the numbers. Some states have two boards, which could issue the same number; supporting them would add the board to this key |
| `state_reported_status` | TEXT CHECK | `active`, `expired`, `lapsed`, `inactive`, `terminated`; reinstatement returns to `active` |
| `status_effective_on` | DATE | When the reported status took effect |
| `issued_on`, `expires_on` | DATE | `issued_on` ≤ `expires_on` |
| `is_unrestricted` | BOOLEAN | Only a full and unrestricted license qualifies (Rule 3 §3.4(a)(2)) |
| `terminated_on` | DATE, NULL | Voluntary termination by the PA (Rule 3 §3.5(a), §3.6(a)) |
| `source` | TEXT CHECK | `manual`, `upload`, `api`, `fsmb`: how the latest change arrived (entered by state staff, uploaded in a file, sent through the API, or reported by FSMB). History keeps each one |
| `verified_by`, `verified_at` | FK `users`, TIMESTAMPTZ | Set together, only when the state of qualifying license verifies the license; a later update to the license keeps them |

Whether a license is in effect on a given day is computed, not stored. Every license a route, an upload, or the API writes goes through the license-record service ([Qualifying licenses](qualifying-licenses.md)).

### `participation_applications`

A PA's application to participate in the compact, decided by their state of qualifying license. Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id` | FK | |
| `kind` | TEXT CHECK | `initial` or `change_qualifying_license_state` (Rule 3 §3.6(a)) |
| `qualifying_license_state_code` | FK `states` | The designated state of qualifying license. There is no basis column: adopted Rule 3 §3.4(a)(2) dropped the draft's tests |
| `qualifying_license_id` | FK, NULL | The on-file license the state of qualifying license linked. Required once `eligible`, because privilege requests build on it |
| `claimed_license_number`, `claimed_license_expires_on` | TEXT, DATE | What the PA entered; the application page for staff of the state of qualifying license compares it with the on-file license |
| `status` | TEXT CHECK | `draft`, `submitted`, `info_requested`, `eligible`, `denied`, `withdrawn`, `eligibility_withdrawn`, and `superseded` |
| `opened_at` | TIMESTAMPTZ | Received by the state of qualifying license; starts the 60-day clock (Rule 3 §3.7(a)). Required once out of `draft` |
| `request_note` | TEXT | The state of qualifying license's request for information |
| `response_note` | TEXT, at most 4000 characters | The PA's reply, sent with the resubmission; history keeps each one |
| `license_verified_at`, `license_verified_by` | | Set together |
| `cbc_completed_on` | DATE | The background check's completion date; never a result (Rule 4 §4.2) |
| `decided_at`, `decided_by` | | Required for `eligible`, `denied`, `eligibility_withdrawn`, `superseded` |
| `denial_reason_code`, `denial_reason_detail` | FK `ref_denial_reasons`, TEXT | A code is required for `denied`; use an `eligibility` reason |
| `withdrawn_at` | TIMESTAMPTZ | Required for `withdrawn` |
| `eligibility_withdrawn_at`, `eligibility_withdrawal_reason` | | Required for `eligibility_withdrawn` (Rule 3 §3.9(b)) |
| `superseded_at` | TIMESTAMPTZ | Required for `superseded`: a later `change_qualifying_license_state` application became eligible (Rule 3 §3.6) |

The sworn statement, set by submit and again by each resubmission. The submit route requires it; there is no CHECK, because rows made before it have none:

| Column | Type | Meaning |
|---|---|---|
| `sworn_name` | TEXT | The name the PA typed |
| `sworn_at` | TIMESTAMPTZ | When the server received it |

The database enforces: `eligible` needs a linked license, `license_verified_at`, and `cbc_completed_on`; one open application (`draft`, `submitted`, `info_requested`) per practitioner; one `eligible` application per practitioner, so a `change_qualifying_license_state` application that becomes eligible supersedes the old one in the same transaction, and the issuance check "participation still eligible" can only find the current one. The queue index is `(qualifying_license_state_code, status)`.

### `attestations`

The statements a PA accepts to apply: for participation from Rule 3 §3.4(a), for a privilege from Rule 3 §3.3(a)(9)–(13). Seeded with drafted texts that await sign-off by the Commission's counsel; a state's jurisprudence attestation is added when the state configures one. Tier: public.

| Column | Type | Meaning |
|---|---|---|
| `code`, `version` | TEXT, INTEGER | Primary key. A wording change is a new version, so an acceptance always names the text the PA read |
| `applies_to` | TEXT CHECK | `participation` or `privilege` |
| `state_code` | FK `states`, NULL | One remote state's own attestation, for a requirement it configures as `attestation`, such as jurisprudence; NULL applies to every state |
| `sort_order` | SMALLINT | Display order within `applies_to` |
| `text` | TEXT | What the PA reads |
| `retired_at` | TIMESTAMPTZ, NULL | No longer asked for |

Only `retired_at` may change; a trigger refuses any other update. Only a `privilege` attestation may name a state. The current version of a code is its highest unretired one (`select_current_attestations` in `repo/attestation.py`). Every state asks for each current `privilege` attestation except `jurisprudence`, which only a state whose `jurisprudence_requirement` is `attestation` asks for.

### `participation_application_attestations`

What a PA accepted on an application, written with `accept_participation_attestation` and checked with `get_out_of_date_attestation_codes` (`repo/attestation.py`). Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `participation_application_id` | FK | |
| `attestation_code`, `attestation_version` | FK `attestations` | |
| `accepted_at` | TIMESTAMPTZ | |

The primary key is `(participation_application_id, attestation_code, attestation_version, accepted_at)`. A trigger refuses any update or delete except when a record is expunged (permanently erased on legal order; ADR-0008): accepting a newer version adds a row, and so does accepting the same version again after the SQL asks for information, since a resubmission accepts every statement again. The latest per code counts. That keeps the submitted record (Rule 5 §5.3) without a history table.

### `privilege_request_attestations`

What a PA accepted for a privilege request, written with the request by `apply_for_privileges` (`privilege_application.py`). Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `privilege_request_id` | FK | |
| `attestation_code`, `attestation_version` | FK `attestations` | |

The primary key is all three columns. A trigger refuses any update or delete except when a record is expunged (permanently erased on legal order). The accepted statements are written once with the request and never change, so there is no history table.

### `credential_lookups`

What NCCPA or FSMB answered about a PA whose application a state is reviewing, written by the Worker with `record_credential_lookup` (`repo/credential_lookup.py`). Tier: States and Commission.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id`, `application_id` | FK | The PA, and the application whose submission caused the lookup |
| `event_id` | FK `domain_events` | The event that caused the lookup. Unique with `provider`, so one event never asks a provider twice |
| `provider` | TEXT CHECK | `nccpa` or `fsmb` |
| `outcome` | TEXT CHECK | `found`; `no_match` (the provider has no such person); `several_matches` (a search found more than one person, so none was taken); `no_report` (the provider knows the person and has no report to give); `failed` (the provider could not be asked) |
| `fetched_at` | TIMESTAMPTZ | |
| `result` | JSONB | The fields the reviewing state is shown. Empty unless the outcome is `found` |
| `raw_response` | JSONB, NULL | The provider's whole answer. No route returns it |

A trigger refuses any update or delete except when a record is expunged (permanently erased on legal order): asking again adds a row, and the newest row for an application and provider is the one shown. There is no history table, so a provider's answer is stored in one place only. Each lookup also writes a `credential_lookup.performed` entry to the audit log.

### `fees`

The versioned fee schedule. Tier: public.

| Column | Type | Meaning |
|---|---|---|
| `state_code` | FK `states`, NULL | The state charging the fee; NULL for the Commission's own fee |
| `fee_type` | TEXT CHECK | `participation` (the fees of the state of qualifying license and the Commission to apply, Rule 3 §3.4(a)(7)), `privilege` (the remote state and Commission fees per privilege, §3.4(c)(4)), `renewal` |
| `amount_cents` | INTEGER | Zero or more |
| `effective_from` | DATE | A new amount is a new row; the amount in force on a day is the latest on or before it. One row per state (or the Commission), type, and date |

`get_fee_cents_in_force` (`repo/fee.py`) reads the amount in force on a day. With no row the Commission's fee is $0, since Rule 6 has set none; a state has no default, and its missing fee is an error. Saving a fee adds a row effective today, or updates today's row if it was already changed today. Changes are kept in `fees_history`.

### `privilege_requests`

A PA's request for a compact privilege in one remote state. Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `participation_application_id`, `practitioner_id` | FKs | The eligible application it rests on |
| `remote_state_code` | FK `states` | |
| `qualifying_license_id` | FK | The license used to apply (Rule 3 §3.5(a)) |
| `status` | TEXT CHECK | `pending_payment`, `submitted`, `issued`, `denied`, `withdrawn`. `withdrawn` is the status Rule 3 §3.7(b)(1) gives a request that is abandoned, and the status of a request still in progress when the PA's eligibility is withdrawn |
| `ql_expires_on_snapshot` | DATE | The license expiry in effect when the PA applied; becomes the privilege's expiry (Rule 3 §3.5(a)). Required once submitted |
| `submitted_at` | TIMESTAMPTZ | Received by the remote state (Rule 3 §3.7(b)); required once submitted |
| `decided_at`, `decided_by` | | Required for `issued` and `denied` |
| `denial_reason_code`, `denial_reason_detail` | FK `ref_denial_reasons`, TEXT | A code is required for `denied`; use a `privilege` reason |
| `withdrawn_at` | TIMESTAMPTZ | Required for `withdrawn` |
| `sworn_name`, `sworn_at` | TEXT, TIMESTAMPTZ | The name the PA typed to swear the request is true, and when the server received it. Both or neither |

One open request (`pending_payment`, `submitted`) per practitioner and remote state. The queue index is `(remote_state_code, status)`. Per-proof verification rows are not built yet.

### `privileges`

A compact privilege issued by a remote state (Rule 4 §4.3(d)). Tier: the state, number, status, and issue date are public, and the expiry date while the privilege is active (Rule 4 §4.5(b)); the deactivation reason and note are states and Commission.

| Column | Type | Meaning |
|---|---|---|
| `privilege_request_id` | FK, unique | |
| `practitioner_id`, `remote_state_code`, `qualifying_license_id` | FKs | |
| `privilege_number` | TEXT, unique | `PA-{state}-{n}`, from `next_privilege_number(state_code, actor_user_id)` |
| `state_privilege_identifier` | TEXT, NULL | The remote state's own identifier, if it issues one (Rule 4 §4.3(d)(1)) |
| `issued_at` | TIMESTAMPTZ | |
| `expires_on` | DATE | Pinned from the request; inclusive |
| `administrator_status` | TEXT CHECK | `active` or `inactive`, set by a state or the Commission |
| `deactivation_reason` | TEXT CHECK | `qualifying_license_adverse_action`, `eligibility_withdrawn`, `qualifying_license_inactive`, `qualifying_license_terminated`, `qualifying_license_state_changed` (Rule 3 §3.6(d)), `state_deactivated`, `commission_deactivated` (the Commission's override). An expired or lapsed license is `qualifying_license_inactive`. Set, with `deactivated_at`, exactly when `inactive` |
| `deactivation_note` | TEXT, NULL | |

The status a user sees (active, expired, encumbered, inactive) is computed, never stored.

`privilege_number_sequences` holds the last number issued per remote state. Take the next with `next_privilege_number(state_code, actor_user_id)`, which returns e.g. `PA-KS-000123`; its upsert locks only that state's row, so issuances in different states never wait on each other.

### `transactions`

One card payment a PA started for one or more of their `pending_payment` privilege requests. Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id` | FK | The PA who paid |
| `status` | TEXT CHECK | `initiated`, then `paid` or `expired` when the payment provider says so |
| `amount_cents` | INTEGER | Above zero; the sum of its line items |
| `provider_ref` | TEXT, unique | The provider's ID for the checkout, such as a Stripe Checkout Session ID |
| `idempotency_key` | UUID, unique | Sent with the call that creates the checkout, so a retried call cannot create a second one |
| `paid_at` | TIMESTAMPTZ | Required for `paid` |
| `expired_at` | TIMESTAMPTZ | Required for `expired` |

The API makes `public_id` and `idempotency_key` before it calls the provider to create the checkout, and writes the row and its line items once the call returns, so every row has its `provider_ref`. `public_id` is the reference the provider sends back with each event about the checkout. A request is in at most one `initiated` transaction: starting again expires the earlier checkout first. Transactions are never deleted; changes are kept in `transactions_history`.

### `transaction_line_items`

One fee a transaction charged for one privilege request. Tier: private.

| Column | Type | Meaning |
|---|---|---|
| `transaction_id`, `privilege_request_id` | FKs | |
| `state_code` | FK `states`, NULL | The state the fee is paid to; NULL for the Commission's fee |
| `fee_type` | TEXT CHECK | The `fees` type; `privilege` for a privilege request |
| `amount_cents` | INTEGER | Above zero: the amount in force when the checkout was created. A fee of $0 has no line |

Written once with the transaction and never changed, so there is no history table. One line per transaction, request, payee, and fee type. A state's payments are its lines, indexed by `state_code`.

### `adverse_actions` and `adverse_action_npdb_categories`

Discipline a state reports against a qualifying license or one privilege (Rule 4 §4.4(a)–(b)). Tier: states and Commission; public only when `is_public`.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id`, `reporting_state_code` | FKs | |
| `against` | TEXT CHECK | `qualifying_license` or `privilege`; exactly the matching target id is set |
| `qualifying_license_id`, `privilege_id` | FKs, NULL | |
| `action_type_code` | FK `ref_adverse_action_types` | |
| `summary`, `order_document_id` | TEXT, FK `documents` | At least one: "a summary of the action taken or a copy of the order" (Rule 4 §4.4(b)(1)) |
| `ordered_on` | DATE | |
| `effective_from`, `effective_until` | DATE, DATE NULL | In force through `effective_until` inclusive, or indefinitely while it is NULL |
| `is_emergency` | BOOLEAN | Shortens the reporting window |
| `is_public` | BOOLEAN, default false | Non-public actions never reach public verification (Rule 4 §4.5(c)–(d)) |
| `reported_at` | TIMESTAMPTZ | Measures the five-business-day window (Rule 4 §4.4(b)(2)) |

`adverse_action_npdb_categories` holds optional NPDB categories, one row per category. Updates to an action are kept in `adverse_actions_history` (Rule 4 §4.4(b)(3)). Reports a PA makes about a non-participating state are not built yet.

### `sii_reports`

A report that significant investigative information exists (Rule 4 §4.4(c)–(d)). Tier: **states and Commission only**, never the PA or the public (ML §8.C); kept apart from `adverse_actions` so no adverse-action query can return it.

| Column | Type | Meaning |
|---|---|---|
| `practitioner_id`, `reporting_state_code` | FKs | The state of qualifying license or a remote state |
| `qualifying_license_id`, `privilege_id` | FKs, NULL | Optional link to what it concerns |
| `description` | TEXT | |
| `contact_name`, `contact_email`, `contact_phone` | TEXT | For follow-up; an email or a phone is required |
| `public_complaint_document_id` | FK `documents`, NULL | "a copy of any public complaint" (Rule 4 §4.4(d)(1)) |
| `determined_on` | DATE | Starts the five-business-day window (Rule 4 §4.4(d)(2)) |
| `reported_at` | TIMESTAMPTZ | |
| `closed_at`, `closed_by` | | Set together when the investigation closes |

### History tables

`practitioners_history`, `qualifying_licenses_history`, `participation_applications_history`, `fees_history`, `privilege_requests_history`, `privileges_history`, `transactions_history`, `adverse_actions_history`, and `sii_reports_history`, plus `states_history`, which has `state_code` in place of `entity_id`. Columns: `entity_id`, `changed_at`, `changed_by`, `effective_at`, and `previous`, `updated`, `removed` as JSONB. Append-only (ADR-0008). Written with `history.write_history` ([platform contract](platform-contract.md)). Tier: the same as the entity's, since history copies its values.

## Computed status

A status a rule derives is computed on read, never stored. Three SQL functions are the only place status day arithmetic lives (ADR-0006). Each takes the date to evaluate; each has a view that evaluates it as of `compact_today()`. End dates are inclusive. Tier: follows the underlying record. The queries, the view models, and the rule each case encodes are in `licensing_api/repo/status.py`; the `post-apply` migration hook creates or replaces the functions and views on every startup (ADR-0005). The functions read tables that several features write, so a change to one is reviewed as a change to every feature (ADR-0005).

### `qualifying_license_status_on(as_of)` and `v_qualifying_license_status`

Returns `qualifying_license_id` and `status`, taking the first that applies:

1. `terminated`: the PA voluntarily terminated it on or before `as_of` (`terminated_on`).
2. The state's reported status, if not `active`: `expired`, `lapsed`, `inactive`, `terminated`.
3. `expired`: `as_of` is after `expires_on`.
4. `encumbered`: an adverse action against the license is in force.
5. `active`.

The reported status is the current one; `as_of` applies to the dates.

### `privilege_status_on(as_of)` and `v_privilege_status`

Returns `privilege_id`, `status`, and `status_reason`, taking the first that applies (ADR-0005):

1. `inactive`, with the `deactivation_reason` as `status_reason`.
2. `expired`: `as_of` is after the pinned `expires_on`. Renewing the license does not change this (Rule 3 §3.5(a)).
3. `encumbered`: an adverse action against this privilege is in force.
4. `active`.

An adverse action against the qualifying license reaches privileges through the cascade that deactivates them, not through this function.

### `compact_eligibility_on(as_of)` and `v_compact_eligibility`

Returns, for every practitioner, `is_barred` and `eligible_again_on` (ML §4.A.8):

- A PA is barred while an adverse action against a qualifying license is in force.
- Once it ends, the bar lasts two years from the first unrestricted day: `eligible_again_on = effective_until + 1 day + 2 years`. With several actions, the latest end wins.
- `eligible_again_on` is NULL while any such action has no end date, and for a PA never barred.
- Actions that start after `as_of`, and actions against a privilege, do not bar.
