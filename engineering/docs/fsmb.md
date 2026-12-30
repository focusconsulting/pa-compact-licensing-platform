# FSMB integration

The system reads a practitioner's current report from the Federation of State
Medical Boards' Physician Data Center (PDC) API: identity, education,
licenses, NPI, certifications, DEA registrations, and board orders. It finds
the practitioner's FID, which addresses the report, with FSMB's Physician
Search. The client is [`licensing_api/fsmb.py`](../api/licensing_api/fsmb.py). Why it is built
this way, and why the local stand-in is WireMock, is in
[ADR-0022](../adrs/0022-fsmb-client-and-mock.md).

FSMB's own documentation:

- [Get Current Report Data](https://github.com/fsmb/pdc-api/blob/main/docs/members-v1/get-current-report-data.md)
  and the [PDC report definition](https://github.com/fsmb/pdc-api/blob/main/docs/definitions/report.md)
- [Getting started](https://github.com/fsmb/api-docs): authentication, errors, terminology
- [Physician Search v2](https://github.com/fsmb/pdc-api/blob/main/docs/search-v2/search.md)
- OpenAPI documents: [v1](https://services-pdc-demo.fsmb.org/swagger/v1/swagger.json)
  (reports) and [v2](https://services-pdc-demo.fsmb.org/swagger/v2/swagger.json) (search)

## Browse the API

```bash
just fsmb-docs        # from the repo root; then open http://localhost:8084
```

Swagger UI reads FSMB's document from the demo server each time, so it shows
what FSMB publishes today. "Try it out" calls FSMB's demo server and needs
FSMB-issued credentials.

To try the call with no credentials, point Swagger UI at the mock instead:

```bash
just fsmb-try         # from the repo root, with the mock running; then open http://localhost:8086
```

Click **Authorize** (the local credentials are filled in), then **Execute**.
The page shows only the one call, with a FID from the
[mock's table](../mocks/fsmb/README.md#reports) filled in.

## Reading a report

```http
GET {FSMB_API_URL}/v1/rosters/{customerKey}/members/{fid}/reports/current/data
Authorization: Bearer {access_token}
```

- `fid` is the Federation ID: exactly nine digits. The client refuses anything
  else before calling.
- `customerKey` is `me`, the roster the client credentials belong to.
- FSMB answers only for members of the Commission's roster. A `404` means
  "not on our roster, or no report", not "no such physician". The system is
  read-only on FSMB: it never adds members to the roster or generates reports
  (`pdc.member_write`).
- The bearer comes from `POST {FSMB_API_URL}/connect/token`, a form with
  `grant_type=client_credentials`, the client ID and secret, and
  `scope=pdc.member_read pdc.search`: reading reports and searching. FSMB's
  credentials must allow both, or every call fails at the grant.

### Finding a PA's FID

A PA doesn't know their FID, and nothing in the uniform data set holds it.
`search_physicians` finds it with FSMB's
[Physician Search v2](https://github.com/fsmb/pdc-api/blob/main/docs/search-v2/search.md);
v1 is deprecated.

```http
POST {FSMB_API_URL}/v2/rosters/{customerKey}/search
Authorization: Bearer {access_token}

{"name": "Alexa Wood Checkey", "birthDate": "1988-09-02", "practitionerType": "PA"}
```

- `name` (3 to 160 characters) is required, with at least one of
  `birthDate`, `npi`, or `licenseNumber`. `licenseState` (the full state
  name), `medicalSchool`, and `graduationYear` narrow it further; FSMB asks
  for as much as the caller has. The client always sends
  `practitionerType: PA` and leaves out what it wasn't given.
- The client refuses a search with none of the three, or with a value that
  breaks FSMB's constraints, before calling, with a `ValueError` that names the
  fields, never their values.
- FSMB answers `200` with the first page of physicians who may match. An
  empty page is no match. It doesn't say how it orders them, so
  `get_fid_of_single_match` takes an FID only when exactly one physician matched: taking
  the wrong one would attach another person's record. Several, or none, is
  `None`, and the caller has to find the PA another way.
- Search never adds anyone to the roster.

Nothing calls `search_physicians` yet. The caller stores the FID it finds on the
practitioner (`practitioners.fsmb_fid`, not built yet). Reading the report
still needs the PA on the Commission's roster with a report generated; the
system does neither, so until both have happened the report call answers
`404` or `204`.

#### Where FSMB contradicts itself

The models follow the written documentation and its examples where they
disagree with the v2 OpenAPI document:

- The document says the `200` is one `{fid, name}`. The documentation and
  every example send a paged list, `{metadata: {page, pageSize, totalItems},
  items: [...]}`. `test_the_search_response_still_differs_from_the_written_documentation`
  fails when FSMB changes either.
- The documentation defines each result's `name` as an object,
  `{"fullName": ...}`, but every example sends a string. The model takes a
  string; if FSMB sends the object, `FSMB body rejected` names
  `items.0.name`, and the model changes as in
  [Recording a difference](#recording-a-difference).
- The documentation allows `practitionerType` up to 5 characters, the
  document 2. The request follows the document; `PA` fits both.

### The report

`FsmbReport` and its 22 nested models mirror FSMB's
[OpenAPI document](https://services-pdc-demo.fsmb.org/swagger/v1/swagger.json)
exactly. Each model is named after its schema (`ReportLicense` is
`FsmbReportLicense`), with the same fields, required fields, nullability,
types, lengths, and patterns, and it rejects any field the document doesn't
name. A field FSMB leaves out is `None`. Where the document allows a field to
be left out but not to be `null` (for example `medicalEducation`), a `null` is
rejected.

| Field | Holds | Rule it informs |
|---|---|---|
| `fid`, `report_id`, `as_of_date_time_utc` | Which report this is, and when FSMB generated it | |
| `board_action_status` | `Cleared` (no board actions) or `Alerted` (one or more) | ML §4.A.7–8 |
| `board_orders` | Each disciplinary order: the board, its dates, and its actions (code, prejudicial, term, stayed, comments) and bases | ML §4.A.7–8 |
| `names.legal`, `names.other` | Legal name and other names | Rule 4 §4.3(c)(1)–(2) |
| `birth_date` | Month, day, and year, any of which may be missing; `date` only when all three are known | §4.3(c)(4) |
| `medical_education` | School (with CIBIS code), graduation year, and degree, each with whether FSMB verified it | §4.3(c)(9) |
| `licenses` | Each license: issuing board, type, status, number, issue and expiration dates | §4.3(c)(11), ML §4.A.6 |
| `npi` | NPI numbers | |
| `abms`, `aoa` | Specialty board certifications | |
| `dea` | DEA registrations: number, expiration, schedules, location | ML §4.A.4 |

Every report section carries the `report_date` on which FSMB received it.

The document types every date as `date-time`, and FSMB sends calendar dates as
midnight with no zone (`2010-07-01T00:00:00`), so they arrive as naive
`datetime`. Code that stores one takes `.date()`: a calendar date is a `DATE`
(constitution Principle XIII). `as_of_date_time_utc` is an instant, so a value
without a zone is taken as UTC.

### The document is the starting point, real reports the final word

The models follow FSMB's OpenAPI document because it is all we have until
FSMB issues demo credentials. Real reports may differ from it, and when they
do, the models change to fit what FSMB actually sends.

Two differences are already likely: FSMB's
[sample report](https://github.com/fsmb/pdc-api/blob/main/docs/members-v1/get-current-report-data.md)
breaks its own document twice.

- `licenses[].issuerName` has `maxLength: 5`, but the sample sends state
  names such as `"NEW HAMPSHIRE"`. The mock sends two-letter codes.
- ABMS certifications require `meetsMocRequirements`, `certificateDuration`,
  and `occurrenceType`, which the sample leaves out.

The models stay strict until a real report shows the difference. Relaxing them
early would hide other differences.

#### Finding a difference

A report that doesn't fit raises `FsmbError` and logs `FSMB body rejected`
with `rejected_fields`: each field's path and the reason, never its value.

```text
licenses.0.issuerName (string_too_long), abms.certifications.0.occurrenceType (missing)
```

To check a member by hand, point `FSMB_API_URL` and the credentials in a
local env file at FSMB's demo server, then:

```bash
cd engineering/api
just env-file=.env.fsmb-demo fsmb-check 999999915   # says whether the report fits; prints no report data
```

#### Recording a difference

For each rejected field:

1. Change the field in [`fsmb.py`](../api/licensing_api/fsmb.py) to what FSMB
   sends: a longer length, a nullable or optional field, or a new field.
2. Add it to `DEVIATIONS` in
   [`test_fsmb_openapi.py`](../api/tests/test_fsmb_openapi.py), keyed by
   schema and property, with the evidence: which environment, which FID, what
   FSMB sent, and the date. The test frees only that property; every other
   field stays held to the document.
3. Make the mock's reports send the real shape, so local runs and CI see it.
4. Tell FSMB (`pdc@fsmb.org`) that their document is wrong there. If they fix
   it, `just fsmb-openapi` brings the fix in, and the entry can be removed.

#### When FSMB changes the document

```bash
cd engineering/api
just fsmb-openapi                    # refresh tests/fsmb_openapi.json (v1) and fsmb_openapi_search.json (v2)
just test tests/test_fsmb_openapi.py # fails on each field, constraint, or response that changed
```

The same test checks that every report and search result the mock serves fits
the models.

## Environments

| Environment | `FSMB_API_URL` | Credentials |
|---|---|---|
| Local and CI | `http://localhost:8083`, the `fsmb-mock` container | `local-fsmb-client` / `local-fsmb-secret` in [`.env.example`](../api/.env.example) |
| Staging | `https://services-pdc-demo.fsmb.org` | FSMB's demo credentials, in `staging-fsmb-credentials` |
| Prod | `https://services-pdc.fsmb.org` | FSMB's production credentials, in `prod-fsmb-credentials` |

The URL is the `fsmb_api_url` OpenTofu variable, set in each environment's
`app.tfvars`. Only the Worker and scheduled jobs get FSMB settings: calls to
other services run outside requests (constitution Principle VI).

| Setting | Purpose |
|---|---|
| `FSMB_API_URL` | Base URL for the token, report, and search calls |
| `FSMB_CLIENT_ID`, `FSMB_CLIENT_SECRET` | Client credentials FSMB issues; from Secrets Manager in AWS |
| `FSMB_CUSTOMER_KEY` | The roster path segment; `me` |

### Setting the credentials in AWS

OpenTofu creates `<environment>-fsmb-credentials` with empty values and never
holds the real ones. When FSMB issues credentials (contact `pdc@fsmb.org`;
ask for the `pdc.member_read` and `pdc.search` scopes):

```bash
aws secretsmanager put-secret-value --secret-id staging-fsmb-credentials \
  --secret-string '{"client_id":"...","client_secret":"..."}'
```

Then force a new Worker deployment so its tasks read the new value.

## Run locally

`fsmb-mock` is one of the local services. Its reports and answers are listed
in [`engineering/mocks/fsmb/README.md`](../mocks/fsmb/README.md). To start the
services from the repository root and call it by hand:

```bash
just services

FSMB_BEARER=$(curl -s -X POST localhost:8083/connect/token \
  -d 'grant_type=client_credentials&client_id=local-fsmb-client&client_secret=local-fsmb-secret&scope=pdc.member_read pdc.search' \
  | jq -r .access_token)

curl -s localhost:8083/v1/rosters/me/members/999999915/reports/current/data \
  -H "Authorization: Bearer $FSMB_BEARER"

curl -s -X POST localhost:8083/v2/rosters/me/search \
  -H "Authorization: Bearer $FSMB_BEARER" -H 'Content-Type: application/json' \
  -d '{"name": "Alexa Wood Checkey", "birthDate": "1988-09-02"}'
```

## What calls FSMB

The Worker asks FSMB about a PA each time the PA submits or resubmits an
application, in the handler `credential_checks.look_up_fsmb_licenses`
(`licensing_api/credential_checks.py`). The API never calls FSMB, so no user
waits on it.

1. The handler uses the FID saved on the PA (`practitioners.fsmb_fid`). When
   there is none, it searches by the PA's legal name and date of birth, and
   saves the FID only when the search finds exactly one person.
2. It reads the PA's current report and stores one
   [`credential_lookups`](data-model.md#credential_lookups) row: each license's
   issuer, type, status, number, and dates, with the whole report beside them.
   Nothing else in the report, such as a board order or a DEA registration, is
   among the fields shown.
3. The row's outcome says how the lookup ended:

   | Outcome | When |
   |---|---|
   | `found` | FSMB gave a report |
   | `no_match` | The search found nobody, or the PA has no date of birth to search by |
   | `several_matches` | The search found more than one person, so no FID was taken |
   | `no_report` | The PA is not on the roster, or FSMB has no report on them yet |
   | `failed` | FSMB could not be asked. The handler still succeeds, and the PA's next resubmission asks again |

The state reviewing the application sees the licenses its own board reported,
beside the license the PA gave
([eligibility review](eligibility-review.md#one-application)). A license from
FSMB is shown to compare; it is not written to the state's
[license records](qualifying-licenses.md).

## Use the client

```python
from datetime import date

from licensing_api.config import settings
from licensing_api.fsmb import REPORT_NOT_READY, BoardActionStatus, create_fsmb_client, get_fid_of_single_match

fsmb = create_fsmb_client(settings)  # one per process: it caches the bearer
report = await fsmb.get_current_report('999999915')
if report is REPORT_NOT_READY:
    ...  # FSMB has the member but no report yet: ask again later
elif report is None:
    ...  # not on the Commission's roster
elif report.board_action_status is BoardActionStatus.ALERTED:
    ...  # report.board_orders says what the boards did

results = await fsmb.search_physicians(name='Alexa Wood Checkey', birth_date=date(1988, 9, 2))
fid = get_fid_of_single_match(results)  # None unless exactly one physician matched
await fsmb.aclose()
```

| Outcome | What the client does |
|---|---|
| `200` | Returns `FsmbReport` |
| `204` | Returns `REPORT_NOT_READY` |
| `404` | Returns `None` |
| `401` | Fetches a new bearer and retries once; a second `401` raises `FsmbError` |
| Credentials refused, any other status, or a connection failure (after two connection retries) | Raises `FsmbError` |
| A body with a missing, malformed, or unknown field | Raises `FsmbError` naming the fields, never their values |
| An FID that is not nine digits | Raises `ValueError` with no call |

`search_physicians` returns `FsmbPhysicianSearchResults` on `200`, retries a `401` once
with a new bearer like a report, and raises `FsmbError` on any other status or
a body that doesn't fit. A search it refuses raises `ValueError` with no call.

## Security impact assessment

- **Data and tier.** A report is PII (name, other names, birth date, NPI, DEA
  number and location, license numbers) and confidential disciplinary
  information (board orders, with free-text comments). Board orders, and
  anything derived from them that is not a public adverse action, are in the
  States and Commission tier: never shown to the PA or the public.
- **Outbound.** A search sends FSMB the PA's name and at least one of their
  birth date, NPI, or license number, plus whatever narrows it. That is PII
  leaving the system, to the party that holds the same physician's record; the
  data-sharing agreement with FSMB has to cover it. Search never adds anyone
  to the roster.
- **Flow.** FSMB → the Worker or a job, over TLS with a bearer scoped to
  `pdc.member_read pdc.search`. Nothing calls the client yet. The ticket that does decides
  which fields are stored, and stores no more than the uniform data set and
  eligibility checks need.
- **Protection.** The client ID and secret live in Secrets Manager, readable
  only by the ECS execution role. The bearer is held in memory and never
  logged.
- **Logging.** Each call logs `FSMB call` with `operation`
  (`grant`, `get_current_report`, or `search`), `status_code`, `outcome`
  (`ok`, `not_ready`, `missing`, `failed`), and `duration_ms`. The FID,
  report contents, search inputs, and search results are never logged. `httpx`'s request log includes URLs, so it
  is raised to `WARNING`. A rejected body raises an error that names the
  fields, not their values, and drops the Pydantic error that would carry them.
- **What could go wrong.** Real reports differ from FSMB's document, or FSMB
  adds a field, and lookups fail until the model follows: the cost of
  rejecting unknown fields (Principle VII). `FSMB body rejected` says which
  fields, so the fix is quick (above). The worst failure is a wrong FID,
  which would attach another physician's identity and board orders to the PA:
  `get_fid_of_single_match` takes one only when FSMB found exactly one physician, and
  once found, the FID addresses the member directly. Searches that find
  several or none leave the PA without an FID rather than guessing.
