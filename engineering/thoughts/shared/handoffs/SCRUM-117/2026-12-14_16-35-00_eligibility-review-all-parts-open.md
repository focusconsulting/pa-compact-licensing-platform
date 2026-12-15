---
date: 2026-12-14T16:35:00-05:00
git_commit: a011c35f009cd4b4e747c9c9b93eef766099578e
branch: feature/SCRUM-117-e2e-and-docs
repository: pa-compact-licensing-platform
task_id: SCRUM-117
status: handoff
---

# Handoff: SCRUM-117 eligibility review, every part open

## Task(s)

Build the state staff's review of a PA's application to join the compact, as stacked pull requests.

- **Completed**: every part of the plan. Eighteen pull requests are open and unreviewed.
- **In Progress**: nothing. The working tree is clean of tracked changes.
- **Planned**: review. When it lands on a part, fix in the branch it names and merge upward.

SCRUM-117 moves to In Review now that the last pull request is open.

## Critical References

- `engineering/thoughts/shared/plans/cross-cutting/2026-12-14-SCRUM-117-eligibility-review.md`: the plan and its Status table.
- `engineering/thoughts/shared/handoffs/SCRUM-117/2026-12-14_14-10-00_eligibility-review-phases-10-and-14.md`: the learnings of the build, which still hold.

## Recent Changes

The stack, each on the one before: #302 → #319 → #320 → #321 → #322 → #323 → #324 → #325 → #326 → #327 → #330 → #331 → #332 → #334 → #336 → #339 → #342 → #343.

Since the last handoff:

| Part | Pull request | What it is |
|---|---|---|
| 10 | #342 | Client: staff enter a license their state has no record of, with a required "Status as of" date (agreed 2026-12-14) |
| 14 | #343 | The end-to-end spec for the acceptance flow on a demo PA seeded for it (Rae Review), FLOW-02's review-actions table, and the Worker's lookups in the architecture doc |

## Learnings

- **The end-to-end spec passed in CI on its first run**, both tests, with the accessibility scans. It cannot be built locally on this machine: `pnpm build` fails on the untracked `Receipt.tsx`.
- **A spec that changes data needs a demo PA of its own.** The specs run in parallel and `pa-dashboard.spec.ts` reads Sam, Ira, Ari, and Dee. A new PA is three edits: `seed/demo.py`, the Cognito mock's `local_licensing.json`, and `docs/demo.md`.
- **CI's runners queue when many branches are pushed at once**: #343's checks took over ten minutes to start.

## Artifacts

- `engineering/client/src/app/applications/case/LicenseEntryForm.tsx`
- `engineering/e2e/tests/eligibility-review.spec.ts`
- `engineering/api/seed/demo.py`, `engineering/mocks/cognito/db/local_licensing.json`, `engineering/docs/demo.md`
- `product/context/flows/02-sql-eligibility-verification.md`, `engineering/docs/architecture.md`
- `engineering/thoughts/shared/prs/SCRUM-117-part-10_description.md`, `SCRUM-117-part-14_description.md` (local, not committed)

## Action Items & Next Steps

1. [ ] Review the eighteen pull requests, from #319 up.
2. [ ] Confirm the five choices listed in the last handoff's "For the CTO to confirm".
3. [ ] After each merge, run `/cleanup SCRUM-117` once the whole stack is in.

## Other Notes

- **Not covered end to end**: a decision from an FSMB license (CI starts no Worker), a not-eligible decision, and the request-and-reply round. Route and component tests cover all three.
- **Not seen in a browser**: the license entry form. The demo seed has no application whose license is missing from the state's records.
- **The `e2e` check fails on every part** for `state-settings.spec.ts`, as on #302.
