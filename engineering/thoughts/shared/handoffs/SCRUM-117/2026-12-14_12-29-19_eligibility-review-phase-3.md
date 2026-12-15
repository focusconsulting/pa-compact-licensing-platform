---
date: 2026-12-14T12:29:19-05:00
git_commit: ba51dfada57206a354c57d5ece9fd81d738fcf26
branch: feature/SCRUM-117-review-case
repository: pa-compact-licensing-platform
task_id: SCRUM-117
status: handoff
---

# Handoff: SCRUM-117 eligibility review, starting Phase 3

## Task(s)

Build the state staff's review of a PA's application to join the compact: the queue, the case view, asking for information, the decision, and the NCCPA and FSMB lookups. The plan has fourteen phases, each a stacked pull request.

- **Completed**: the plan; the state code path parameter declared once (#319); Phase 1, the two lists (#320); Phase 2, the case (#321). All three are open, pushed, and unreviewed.
- **In Progress**: nothing. The working tree is clean of tracked changes.
- **Planned**: Phases 3 to 14. Next is **Phase 3: API, request information**.

SCRUM-117 is assigned to Michael Kalish and is In Progress. Leave it there until the last pull request opens.

## Critical References

- `engineering/thoughts/shared/plans/cross-cutting/2026-12-14-SCRUM-117-eligibility-review.md`: the plan. Read its Status and Decisions sections first; the decisions were agreed with the CTO and are not to be reopened.
- `engineering/api/licensing_api/routes/application_review.py` and `repo/application_review.py`: the staff routes and queries so far.
- `engineering/api/tests/test_application_review_routes.py`: the test helpers and style to keep.

## Recent Changes

- `engineering/api/licensing_api/consts.py`: `StateCodeInPath`, used by every `/states/{state_code}` route module.
- `engineering/api/licensing_api/routes/application_review.py`: `GET ''`, `GET '/decided'` (`read_general`), `GET '/{application_id}'` (`read_private`, audited as `participation_application.read`).
- `engineering/api/licensing_api/repo/application_review.py`: `is_received_by_state`, `find_license_on_record`, `list_information_requests`, `find_earlier_denial`.
- `engineering/api/licensing_api/information_request.py`: `get_request_note_after`, moved from the dashboard route.
- `engineering/docs/eligibility-review.md` (new) and the permission matrix in `engineering/docs/roles-and-permissions.md`.

## Learnings

- **Stack order**: #302 (`feature/SCRUM-116-license-routes`) → #319 → #320 → #321. Branch each new part from the one before it and open its pull request against that branch.
- **Size limit**: 600 lines of production code a pull request. Phase 1 as planned was about 670 and was split. Measure with `git diff --numstat` before committing.
- **What the client's reviewer asks for** (from `/csg-review` on Phase 1): helper and constant names that say what they do and to what; whole-response comparisons; a refusal asserts its body as well as its status; functions under 25 lines; a plain-language reason after every `# type: ignore`; no constraint names standing in for an explanation.
- **Before each commit**: `/copy-editor:copy-edit` on the staged diff, then `/commit`. No co-author or attribution lines.
- **Every new success response model needs an OpenAPI example** (`tests/test_openapi.py`), and `just openapi` then `pnpm generate` after any route change.
- **Tests on the app's loop**: use `route_db_session` through `_run_on_app_event_loop`; never call it from inside a coroutine already on that loop. Dates in tests are built at 17:00 UTC so they fall on the same day in the reference time zone.
- **`pnpm` needs `ASDF_NODEJS_VERSION=24.11.0`** on this machine; it is not installed for the pinned Node 25.8.2.
- **Calls to NCCPA and FSMB may run only in the Worker** (constitution Principle VI); only the Worker and jobs have their settings. FSMB answers a report only for a PA on the Commission's roster, which is handled outside this work.
- **A decision is refused while the application waits on the PA**, and the database requires a linked license, a verified stamp, and a background-check date for eligible, and a reason code for denied. The plan keeps all of these.

## Artifacts

- `engineering/thoughts/shared/plans/cross-cutting/2026-12-14-SCRUM-117-eligibility-review.md`
- `engineering/thoughts/shared/prs/SCRUM-117-state-code-in-path_description.md`, `SCRUM-117-part-1_description.md`, `SCRUM-117-part-2_description.md` (local, not committed)
- `engineering/api/licensing_api/consts.py`, `routes/application_review.py`, `repo/application_review.py`, `information_request.py`, `routes/dashboard.py`, `routes/__init__.py`, and the four route modules that now import `StateCodeInPath`
- `engineering/api/tests/test_application_review_routes.py`
- `engineering/api/openapi.json`, `engineering/client/src/api/schema.d.ts` (generated)
- `engineering/docs/eligibility-review.md`, `engineering/docs/roles-and-permissions.md`

## Action Items & Next Steps

1. [ ] `git checkout -b feature/SCRUM-117-request-information feature/SCRUM-117-review-case`, then build Phase 3: `POST /states/{state_code}/applications/{application_id}/information-requests` (`write`, 201), through `move_application_to_status` with `EventType.APPLICATION_INFO_REQUESTED`. A status other than submitted is `409 INVALID_TRANSITION`. Tests are listed in the plan.
2. [ ] Phases 4 to 14 in order, one pull request each.
3. [ ] Create the follow-up Jira tickets the plan names, linked to SCRUM-117: military affiliation (C4m); Commission and remote-state access to a state's verification documents; the frames for Moe to draw; whether NCCPA and FSMB responses may be kept (for SCRUM-31).
4. [ ] When a review lands on #319 to #321, fix in the branch it names and merge upward through the stack.

## Other Notes

- **The `e2e` check fails on #319** for `state-settings.spec.ts`, "The Commission adds a member state and makes it live". It also fails on #302. The CTO said to leave it. The checks on #320 and #321 were not looked at.
- **Untracked files in the working tree predate this work** and are not part of it. One, `engineering/client/src/app/application/received/Receipt.tsx`, breaks `pnpm exec tsc --noEmit` locally; filter it out when reading the type check.
- **The local app is stopped.** The Docker services (Postgres, the mocks, maildev) were left running for the tests; `just infra` from `engineering/api/` restarts them with fresh data.
- **Figma**: PA Compact Parts Library, file key `k1W9PxXhtQ3fopcKUePpH9`, page "Board: screens to build from", block C. The plan lists each frame's node ID.
