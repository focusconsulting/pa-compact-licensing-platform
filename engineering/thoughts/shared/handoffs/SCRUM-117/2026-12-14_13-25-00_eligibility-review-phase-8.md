---
date: 2026-12-14T13:25:00-05:00
git_commit: d93d62f60feaa04ff48e87d8f3ed6870bc35b1cf
branch: feature/SCRUM-117-practitioner-record
repository: pa-compact-licensing-platform
task_id: SCRUM-117
status: handoff
---

# Handoff: SCRUM-117 eligibility review, starting Phase 8

## Task(s)

Build the state staff's review of a PA's application to join the compact. The plan has fourteen phases, each a stacked pull request, plus part 6b split from Phase 6.

- **Completed**: every API part. Phases 1 to 7 and 6b are open, pushed, and unreviewed.
- **In Progress**: nothing. The working tree is clean of tracked changes.
- **Planned**: Phases 8 to 13 (the client pages) and Phase 14 (end to end, and docs). Next is **Phase 8: Client, the queue**.

SCRUM-117 is In Progress. Leave it there until the last pull request opens.

## Critical References

- `engineering/thoughts/shared/plans/cross-cutting/2026-12-14-SCRUM-117-eligibility-review.md`: the plan. Its Status table lists every part's branch and pull request. The Decisions are agreed and not to be reopened.
- `engineering/docs/eligibility-review.md`: every staff route, what it returns, and each refusal. Build the client against this.
- `engineering/client/src/api/schema.d.ts`: the generated types for the routes below.

## Recent Changes

| Part | Pull request | What it added |
|---|---|---|
| 3 | #322 | `POST .../applications/{id}/information-requests` in `routes/application_review_actions.py` |
| 4 | #323 | `credential_lookups`, the NCCPA handler in `credential_checks.py`, `certification` on the case |
| 5 | #324 | The FSMB handler, `license.fsmb` on the case |
| 6 | #325 | `POST .../applications/{id}/decision`, `repo/eligibility_decision.py`, `denial_reasons` and `may_find_eligible` on the case |
| 6b | #326 | The three emails worded as frames C1, C7, C7n |
| 7 | #327 | `GET /states/{st}/practitioners/{id}` in `routes/practitioner.py` |

Follow-up tickets SCRUM-246 to SCRUM-250 are created and linked to SCRUM-117.

## Learnings

- **Stack order**: #302 → #319 → #320 → #321 → #322 → #323 → #324 → #325 → #326 → #327. Branch each new part from the one before it. #302 moved once this session; the three branches above it were merged up and pushed before part 3 was cut.
- **Both action routes return the list's row, not the case.** `write` does not include `read_private`. After an action the client goes to the queue, so it needs no more.
- **The case carries what the client must not work out itself**: `may_review`, `may_find_eligible`, `number_matches`, `expiry_matches`, `last_name_differs`, `age_days`, `days_left`.
- **The decision's document upload**: `POST /states/{st}/documents`, then pass the IDs in `document_ids`. A document must be the caller's own, uploaded for that state, unattached, and scanned clean.
- **The state's email links to `/applications/case?id=<application id>`.** Phase 9's page must be at that path.
- **Before each commit**: stage, run the `copy-editor:copy-editor` agent on the staged diff, judge its findings, then commit the code and the plan update as two commits. A finding that drops the sentence saying what a function returns is skipped.
- **CSG's limits are measured, not estimated**: no function over 25 lines (an `ast` walk over the changed files), 600 production lines a pull request (`git diff --numstat`).
- **`just test` takes the env file first**: `just test .env -q tests/<file>`.
- **`pnpm` needs `ASDF_NODEJS_VERSION=24.11.0`**, and `Receipt.tsx` (untracked, not ours) breaks `tsc --noEmit` locally; filter it out.
- **`UPDATE_SNAPSHOTS=1 just test .env tests/test_email_render.py`** rewrites the email snapshots.
- **Figma**: file key `k1W9PxXhtQ3fopcKUePpH9`. Load `/figma:figma-design-to-code`, call `create_session`, then `get_design_context` per frame. The plan lists each frame's node ID. C6b's response is about 25,000 tokens, so read one frame at a time.

## Artifacts

- The plan, and `engineering/thoughts/shared/prs/SCRUM-117-part-{3,4,5,6,6b,7}_description.md` (local, not committed)
- `engineering/api/licensing_api/routes/application_review.py`, `application_review_actions.py`, `practitioner.py`
- `engineering/api/licensing_api/repo/application_review.py`, `credential_lookup.py`, `eligibility_decision.py`, `practitioner_record.py`
- `engineering/api/licensing_api/credential_checks.py`, `handlers.py`, `worker.py`
- `engineering/api/db-migrations/20261215_090000_credential_lookups.sql`
- `engineering/api/tests/test_application_review_routes.py`, `test_credential_checks.py`, `test_practitioner_record_routes.py`
- `engineering/docs/eligibility-review.md`, `nccpa.md`, `fsmb.md`, `data-model.md`, `documents.md`, `qualifying-licenses.md`, `notifications.md`, `roles-and-permissions.md`

## Action Items & Next Steps

1. [ ] `git checkout -b feature/SCRUM-117-queue-page feature/SCRUM-117-practitioner-record`, then build Phase 8: `/applications` and `/applications/decided` from frames C3, C3e, C6r2.
2. [ ] Phases 9 to 13 in order, one pull request each. Phase 13 reads C6bn and corrects the not-eligible history if it differs from the eligible one.
3. [ ] Phase 14: the Playwright spec, the remaining docs, and FLOW-02.
4. [ ] When a review lands on any part, fix in the branch it names and merge upward through the stack.

## Other Notes

- **Three things for the CTO to confirm**, each noted on its pull request:
  - #326: the state's new-application email now names the PA, which `notifications.md` said no email to a state does. The doc now states the one exception.
  - #326: the not-eligible email still gives the reason, which frame C7n does not draw.
  - #325: a PA could have seen a state's document attached to their application; the filter is added with the first thing that attaches one.
- **The `e2e` check fails on every part** for `state-settings.spec.ts`, "The Commission adds a member state and makes it live", as it does on #302. Every other check passes.
- **`data-model-diagram.md` is not regenerated.** It was already two migrations behind.
- **The Docker services are running** with a database migrated to `20261215_090000_credential_lookups`.
