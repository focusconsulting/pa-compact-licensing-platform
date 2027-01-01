# Documents

Proofs, orders, and verification documents that PAs and states upload.
The rules require PAs and states to submit them and the system to keep every
one a state submits (Rule 4 §4.3(e)(4)). A document is never deleted.

## Lifecycle

1. **Upload.** `POST /me/documents` (a PA) or `POST /states/{state_code}/documents`
   (`write` in that state) creates a `pending` document and returns a form
   valid for five minutes. The browser posts the file straight to the bucket;
   the bucket accepts only the declared size and type. Allowed: PDF, PNG, JPEG,
   CSV, DOCX, at most 20 MiB. Event: `document.uploaded`.
2. **Scan.** GuardDuty Malware Protection scans each new object version and tags
   it `GuardDutyMalwareScanStatus` (locally,
   [`malware-scanner`](../mocks/malware-scanner/scanner.py) does the same). The
   Worker reads the tag of each pending document's current version, checks a
   clean file starts like its type, and records `clean`, `infected`, or `error`
   with that version. No result within 15 minutes is `error`. Event:
   `document.scanned`. Log: `Document scanned` with `outcome` and `reason`.
3. **Cancel.** `POST /me/documents/{id}/cancel-upload` records one of a PA's own
   `pending` documents as `error` at once. The browser calls it when its post to
   the bucket fails, and when the PA removes a file that is still being checked,
   so the PA does not wait 15 minutes for a file that never arrived. Once the
   scan has a result it is `409 INVALID_TRANSITION`. The document is kept. Event:
   `document.upload_cancelled`.
4. **Attach.** The feature that owns the record calls `attach_document_to_owner()` in its own
   transaction. A document is attached once and never moves.
5. **Download.** `GET .../documents/{id}/download` returns a link valid for one
   minute to the scanned version, saved as a file. Anything but `clean` is
   `409 DOCUMENT_NOT_CLEAN`. In AWS, the bucket also refuses any version not
   tagged `NO_THREATS_FOUND`, and only GuardDuty may change a version's tags.

`GET .../documents/{id}` returns a document's details, including `scan_status`,
so the client can show when a scan finishes.

## Timings

| What | How long | Set by |
|---|---|---|
| Upload form valid | 5 minutes | `UPLOAD_LINK_LIFETIME` (`documents.py`) |
| GuardDuty scans and tags a version | AWS publishes no figure; measure it in staging | GuardDuty |
| Local stand-in tags a version | within 2 seconds | `POLL_SECONDS` (`malware-scanner`) |
| Worker looks again when nothing was due | 1 second | `IDLE_POLL_INTERVAL` (`worker.py`) |
| Worker rechecks one pending document's tag | at most every 5 seconds | `RECHECK_INTERVAL` (`scans.py`) |
| No tag, so recorded as `error` | 15 minutes after the document was created | `SCAN_TIMEOUT` (`scans.py`) |
| File picker asks for `scan_status` | every 2 seconds | `SCAN_POLL_MS` (client `lib/documents.ts`) |
| Download link valid | 1 minute | `DOWNLOAD_LINK_LIFETIME` (`documents.py`) |

So once GuardDuty tags a file, the user sees the result within about 7 seconds:
up to 5 for the Worker's recheck and 2 for the file picker's next poll. The
timeout counts from creation, not upload, so a file posted just before its form
expires still has 10 minutes to be scanned. The scan loop runs apart from event
delivery and email, so neither delays the other.

## Who may see a document

The owner's record decides (Rule 4 §4.5; `repo/document_scope.py`). Out of scope
is `404` (constitution Principle II).

| Owner | PA (`/me`) | State staff (`/states/{s}`, `read_private`) |
|---|---|---|
| practitioner | theirs | `s` holds a license or privilege of the PA |
| participation application | theirs, unless a state uploaded it | `s` is its state of qualifying license |
| privilege request | theirs | `s` is its remote state |
| adverse action, SII report | never | `s` reported it, or holds a license or privilege of the PA |
| state | no | `s` is that state |
| none yet, or ingestion batch | they uploaded it | it was uploaded under `/states/{s}` |

A state may attach proof of what it checked to its decision on an application
([eligibility review](eligibility-review.md#recording-the-decision)).

`/commission` (`compact_admin`) sees every document. Every staff download writes
`document.downloaded` to the audit log; a PA reading their own does not.
