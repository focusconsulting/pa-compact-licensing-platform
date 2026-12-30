# FSMB mock

[WireMock](https://wiremock.org/docs/) with fixed answers to the three calls
the API makes to the Federation of State Medical Boards (FSMB): get a token,
read a practitioner's report, and search for a practitioner. The calls are
described in [`engineering/docs/fsmb.md`](../../docs/fsmb.md).

It needs no setup. It starts with the other local services, on
<http://localhost:8083>, and the `FSMB_*` values in
[`engineering/api/.env.example`](../../api/.env.example) point the API at it.
From the repository root:

```bash
just up
```

`just fsmb-try` (repository root) opens the report call in Swagger UI.

To add or change an answer, edit a file in [`mappings/`](mappings/) and
rebuild the mock. This deletes all local data. From the repository root:

```bash
cd engineering/api
just infra
```

[`test_fsmb_openapi.py`](../../api/tests/test_fsmb_openapi.py) checks every
report against FSMB's OpenAPI document, and every search answer against what
the API expects.

## How it differs from FSMB

- It knows only the practitioners in the tables below, which are invented or
  taken from FSMB's examples.
- It accepts one client ID and secret, those in `.env.example`, and always
  issues the same token, `local-fsmb-token`.
- Its search answers follow FSMB's written documentation where FSMB's OpenAPI
  document disagrees with it
  ([`fsmb.md`](../../docs/fsmb.md#where-fsmb-contradicts-itself)).

## Reports

`GET /v1/rosters/{customerKey}/members/{fid}/reports/current/data` answers by
FID, FSMB's nine-digit ID for a practitioner. `customerKey` may be anything.

| FID | Response |
|---|---|
| `999999915` | A report with a board order and a DEA registration |
| `999999907` | A report with one license, one certification, and no orders |
| `999999923` | A report with only the fields FSMB requires: a last name and a birth year |
| `999999931` | `204`: FSMB has no report yet |
| `999999949` | `503`: FSMB is unavailable |
| any other nine digits | `404` |
| anything else | `400` |
| any FID, without the token | `401` |

## Search

`POST /v2/rosters/{customerKey}/search` answers by the JSON body sent:

| Body | Response |
|---|---|
| `name` `Alexa Wood Checkey` and `birthDate` `1988-09-02` | One match, FID `999999907` |
| `name` `Philip James Testman` and `licenseNumber` `TEST2222` | One match, FID `999999915` |
| `name` `Pat Common`, with anything else | Two matches |
| any other body | No match |
| any body, without the token | `401` |
