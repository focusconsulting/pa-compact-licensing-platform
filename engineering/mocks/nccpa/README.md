# NCCPA mock

[WireMock](https://wiremock.org/docs/) with fixed answers to the two calls the
API makes to the National Commission on Certification of Physician Assistants
(NCCPA): get a token, and read a PA's certification status. The calls are
described in [`engineering/docs/nccpa.md`](../../docs/nccpa.md).

It needs no setup. It starts with the other local services, on
<http://localhost:8082>, and the `NCCPA_*` values in
[`engineering/api/.env.example`](../../api/.env.example) point the API at it.
From the repository root:

```bash
just up
```

`just nccpa-try` (repository root) opens the status call in Swagger UI.

To add or change an answer, edit a file in [`mappings/`](mappings/) and
rebuild the mock. This deletes all local data. From the repository root:

```bash
cd engineering/api
just infra
```

[`test_nccpa_openapi.py`](../../api/tests/test_nccpa_openapi.py) checks every
`200` answer against NCCPA's OpenAPI document.

## How it differs from NCCPA

- It knows no real PAs. The PA ID sent decides the answer, as in the table
  below.
- It accepts one client ID and secret, those in `.env.example`, and always
  issues the same token, `local-nccpa-token`.
- It answers `404` for a PA ID it has no answer for. NCCPA does not document
  what it answers for a PA it does not know, so `404` is an assumption
  ([`nccpa.md`](../../docs/nccpa.md#open-questions-for-nccpa)).

## PAs

`POST /CertificationStatus` with the body `{"id": "<PA ID>"}`:

| PA ID | Response |
|---|---|
| `1000020` | `Certified`, with no certification or expiration date |
| `1000029` | `Not Certified - Revoked` |
| `1000033` | `503`: NCCPA is under maintenance |
| `1000044` | `429`: too many requests |
| any other number ending `0` | `Certified` until 2028-12-31 |
| any other number ending `9` | `Not Certified`: certification ended on 2024-12-31 |
| any other number | `404` |
| anything else | `400` |
| any PA ID, without the token | `401` |
