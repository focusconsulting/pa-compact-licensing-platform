# Demo Data

`just seed demo` fills a migrated local database with a practitioner in every application, privilege request, privilege, and license status, so a demonstration can show screens before the features that create the data exist. It is local tooling: never a migration, never in the image (constitution Principle IV).

```bash
cd engineering/api
just infra          # reset the local services (deletes local data)
just migrate
just seed           # the administrator logins
just seed demo
```

Dates count from the compact's today, so every status holds whenever the seed runs. Rows get history but no events, so no email goes out. An application reaches its status one step at a time, each history row dated when that step took effect, so the dashboard's timeline shows every step. Each practitioner has an address and NCCPA number, and each application past `draft` has its license, sworn statement, and accepted statements. A second run is refused; `just infra` resets. `tests/test_demo_seed.py` checks every status below against the status views.

## Who to sign in as

Every login uses the password `Local-Passw0rd!` against the Cognito mock, then the code `just totp <email>` prints.

| Email | Role | For |
|---|---|---|
| `kansas.staff@demo.example` | KS `state_staff`, with `read_private` and `write` in KS | Kansas applicants and licenses |
| `kansas.reviewer@demo.example` | KS `state_staff`, with the same permissions | The end-to-end tests of a withdrawal and a rescission |
| `kansas.admin@demo.example` | KS `state_admin`, with `read_private` and `admin` in KS | Kansas, and its staff and settings |
| `oklahoma.staff@demo.example` | OK `state_staff`, with `read_private` and `write` in OK | Privileges in Oklahoma, the remote state |

Every practitioner below signs in as a `licensee` at `<first name>.<surname>@demo.example`, such as `sam.submitted@demo.example` or `eli.withdrawn-eligibility@demo.example`, and sees their own dashboard.

The logins from `just seed` are `admin` and see everything.

## The compact

KS, OK, MO, and CO are members and live, each with a $100 privilege fee; the Commission's participation fee is $50. OK asks a PA applying for a privilege to accept its jurisprudence attestation, and MO asks for an uploaded proof that they met its jurisprudence requirement.

## Practitioners

Each practitioner's surname names what they show. Kansas is the state of qualifying license unless noted. Kansas has verified every detail of each practitioner it found eligible, so those practitioners can change only their address, phone, and email.

| Practitioner | Application | Privilege requests and privileges | Qualifying license | Compact eligibility |
|---|---|---|---|---|
| Dana Draft | `draft` | | `expired` | not barred |
| Sam Submitted | `submitted` | | `active` | not barred |
| Rae Review | `submitted`; the end-to-end test of a state's review finds Rae eligible | | `active` | not barred |
| Ira Info | `info_requested` | | `active`; a CO license `terminated` | not barred |
| Ari Asked-Again | `info_requested` again, after a reply and a resubmit | | `active` | not barred |
| Ines Incomplete | `info_requested`, with no reply in 60 days; the end-to-end test of a withdrawal withdraws it | | `active` | not barred |
| Dee Denied | `denied` (NCCPA not current) | | `inactive` | not barred |
| Wren Withdrawn | `withdrawn` by Kansas, after a request went unanswered for 60 days | | `lapsed` | not barred |
| Sol Superseded | `superseded`, then `eligible` for a change of state of qualifying license to MO | | `active` in KS and MO | not barred |
| Avery Active | `eligible` | OK `issued`, privilege `active`; MO `submitted`, both paid in one transaction; CO `pending_payment`, with one checkout `expired` | `active` | not barred; a closed SII report from MO |
| Pia Expired | `eligible` | OK `issued`, privilege `expired`; MO `denied`; CO `withdrawn` | `active` | not barred |
| Enzo Encumbered | `eligible` | OK `issued`, privilege `encumbered` by an OK suspension in force | `active` | not barred; an open SII report from OK |
| Remy Rescind | `eligible`; the end-to-end test of a rescission rescinds it | OK `issued`, privilege `active`; MO `submitted`, both paid in one transaction; CO `pending_payment` | `active` | not barred |
| Eli Withdrawn-Eligibility | `eligibility_withdrawn` | OK privilege `inactive` (eligibility withdrawn) | `active` | not barred |
| Lex License-Action | `eligible` | OK privilege `inactive` (license adverse action) | `encumbered` by a KS suspension in force | barred, with no end date |
| Bea Barred-Until | | | `active`; a KS suspension ended a year ago | barred until two years after it ended |
| Ned Bar-Ended | | | `active`; a KS suspension ended three years ago | no longer barred |

## A demonstration

1. Sign in as `avery.active@demo.example`: an eligible PA's license and privileges. `sam.submitted@demo.example` shows an application under review, `dee.denied@demo.example` a denial, and `bea.barred-until@demo.example` why a barred PA can't apply. `pia.expired@demo.example` can apply for privileges in OK, MO, and CO.
2. Sign in as `kansas.staff@demo.example`: a state staff member, scoped to Kansas. Under "Applications to review", open Ines Incomplete to withdraw an application whose PA did not reply in 60 days. Under "View decided applications", open Remy Rescind to rescind a PA's eligibility, which ends their Oklahoma privilege and their two open requests.
3. Signed out, open `/verify` and search for Avery Active: public verification. Pia Expired shows an expired privilege; Lex License-Action and Enzo Encumbered show "Inactive" and no reason.
4. Show the statuses the views compute, which the screens read:

   ```bash
   docker compose -p pa-compact exec postgres psql -U licensing -d licensing -c \
     "SELECT p.legal_first_name, p.legal_last_name, s.status, s.status_reason
        FROM v_privilege_status s
        JOIN privileges v ON v.id = s.privilege_id
        JOIN practitioners p ON p.id = v.practitioner_id
       ORDER BY 2"
   ```

As a feature adds its screens, add the step that shows them here.
