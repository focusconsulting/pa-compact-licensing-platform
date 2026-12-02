---
date: 2026-12-02T18:52:09-05:00
git_commit: e3568b325c2e74211b62b6310b593b85087c67ca
branch: docs/SCRUM-212-handoff
repository: pa-compact-licensing-platform
task_id: SCRUM-212
status: handoff
---

# Handoff: SCRUM-212 Delivering to CSG and answering its review

## Task(s)

Work is delivered to the client's repository, `csg-org/pa-compact-data-system`, as a stack
of eight pull requests (their #3 to #10, one per layer). CSG's technical lead (GitHub
`jlkravitz`) and CodeRabbit review them. This session cleaned every layer for that reviewer
and answered his reviews of #3, #4, and #5.

- **Completed**
  - All eight layers cleaned of Focus-specific content and internal references, and reworded
    in plain language (Focus PRs #259, #260, #264–#269). The whole stack was rebuilt from
    `main` at `159edc0` and force-pushed on 2026-12-02.
  - CodeRabbit's findings on CSG #3 (docs) and #4 (infrastructure): #270 and #272, merged.
  - Dependency audit cleared: #268, merged.
- **In Progress**
  - **Focus PR #274** answers the lead's 50 comments on CSG #5. Open, all checks pass, needs
    review.
  - **Focus PR #261** (reviewer guidance in `AGENTS.md`, `/csg-review`, copy-edit plugin):
    approved, not merged.
- **Planned**
  - Rebuild and push the whole stack once #274 merges. `main` is already ahead of what CSG
    has: #270, #272, and the SCRUM-111/112 feature stack (#217–#220, which carries the
    BusyBox fix) merged after the last push.
  - Review passes on CSG #6 to #10 have not been done. Check each for comments first.

## Critical References

- `.claude/commands/deliver.md` - the delivery procedure. `scripts/deliver/deliver.sh` builds
  one layer; `focus-specific.txt`, `exclude.txt`, and `unchecked.txt` beside it control what
  may be delivered.
- `engineering/thoughts/shared/prs/SCRUM-212-csg-pr5-replies.md` (local, uncommitted, in the
  main checkout) - drafted replies to all 41 open threads on CSG #5.
- `AGENTS.md` on branch `feature/SCRUM-212-csg-review-guidance` (#261) - "Writing for the
  client's reviewer": the rules every cleanup applied.

## Recent Changes

On branch `fix/SCRUM-212-csg-pr5-feedback` (#274):

- `engineering/api/licensing_api/repo/history.py`, `repo/audit_log.py`,
  `repo/document_owner.py` - `write` is `write_history`, `write` is `write_audit_entry`,
  `attach` is `attach_document_to_owner`; 29 call sites and
  `engineering/docs/platform-contract.md` follow.
- `engineering/api/licensing_api/auth.py` - refuses a token whose `email_verified` claim is
  not true.
- `engineering/api/licensing_api/repo/document_scope.py` - `_holds` is
  `_holds_license_or_privilege_in_state`, argument typed as a column.
- `engineering/api/tests/docs/` - the two tests that check a document against the code, moved
  here with a README.
- `engineering/api/tests/` - test renames, added accepted-case assertions, one test removed.
- `engineering/docs/roles-and-permissions.md` - one role per account.

## Learnings

- **Rebuild the whole stack from one `main` commit.** The layers are coupled: tests read
  docs, `openapi.json` and `client/src/api/schema.d.ts` mirror API docstrings, and the
  end-to-end tests sign in as a seeded user. Rebuilding some layers left CSG's stack
  inconsistent three times.
- **Always list every comment on a CSG pull request, with no date filter.** I reported "no
  feedback on #5" after filtering for comments newer than a date; there were 50.
- **Confirm a merge before rebuilding.** The CTO often says a PR is merged a moment before
  GitHub shows it. Check `gh pr view <n> --json state` and stop if it is not `MERGED`.
- **Model docstrings are published.** Changing one changes `openapi.json` (`just openapi`)
  and the client's generated types (`pnpm generate`); `tests/test_openapi.py` and the client
  workflow fail otherwise.
- **`pnpm` in a worktree:** run it as `npx -y pnpm@10.32.1 …`; the asdf shim has no version.
- **API tests in a worktree:** copy `.env.example` to `.env` and set `DB_PORT='5433'`. The
  main checkout's `.env` uses old S3 variable names and fails 36 storage tests.
- **`tofu validate` in a worktree:** reuse the main checkout's providers with
  `TF_DATA_DIR=<main>/…/opentofu/.terraform/validate`; a fresh download is 1.3 GB and the
  disk has been full.
- **Never `git add engineering`**: it sweeps in the uncommitted PR description files under
  `engineering/thoughts/shared/prs/`. Add paths, or use `git add -u`.
- **yoyo identifies a migration by file name**, so comment-only edits to applied migrations
  are safe. They are still an exception to Principle XIV and each PR says so.

## Artifacts

- Delivery clone: `~/Developer/focus/pa-compact/pa-compact-data-system` (remote `origin` is
  `csg-org`). All eight path lists: `~/Developer/focus/pa-compact/delivery-lists/`.
- Working checkout: `~/Developer/focus/pa-compact/pa-compact-SCRUM-212-refs` (a worktree;
  remove it when this work ends).
- PR descriptions, local and uncommitted: `engineering/thoughts/shared/prs/SCRUM-212-*.md` in
  that worktree.
- Jira, created this session: SCRUM-217 (access tokens in place of ID tokens), SCRUM-218
  (database refuses deletes of core records), SCRUM-219 (research: more than one role per
  account).

## Action Items & Next Steps

1. [ ] Get #274 reviewed and merged. Open feature branches that call `history.write`,
   `audit_log.write`, or `attach` need the new names afterwards.
2. [ ] Rebuild all eight layers from `main` and show the CTO the result before pushing.
   Expect the SCRUM-111/112 feature work to appear in the API and client layers; run it
   through the delivery check, which may stop on new internal references.
3. [ ] After the push, the CTO posts the replies in `SCRUM-212-csg-pr5-replies.md`.
4. [ ] Set the repository variable `ZAP_TARGET_URL` to the staging address. The nightly ZAP
   scan has skipped since #269 merged. The CTO has not said to set it.
5. [ ] Merge #261.
6. [ ] After the next staging deploy, request an API path that does not exist and confirm a
   JSON `404` comes back (the fix in #272 was not reproduced against a deployed environment).
7. [ ] 2026-12-04: remove the `terser` advisory from the audit's ignore list and from
   `engineering/docs/security/false-positives.md`, and bump it. 2026-12-12: the same for
   `cross-spawn`.
8. [ ] Review CSG #6 to #10 for comments, then the same pass as #5.

## Other Notes

- **Decisions the CTO made, which the next agent should not reopen:**
  - Compact rule citations (`Rule 4 §4.5`, `ML §8.C`) stay as written. Naming the Commission
    in each is a possible large follow-up.
  - ADR references stay in delivered code and docs; the CTO is asking CSG to accept ADRs
    back. They are dead links in CSG's repository until then. The CTO's reply on CSG #5's
    migrations thread says "Dropping the ADRs", which conflicts with this.
  - The constitution is delivered as it stands (`scripts/deliver/unchecked.txt`).
  - No flow documents are delivered; the tests that read them are in
    `engineering/api/tests/flows/`, which is excluded.
  - How the data model diagram is kept current is undecided. A generator script was written
    and deliberately left out; it is at `engineering/api/scripts/schema_diagram.py` in commit
    `b5ddf7a` on `main`, and removed by `4f92fbe`.
  - The `__tablename__` comment on every model stays.
- **Left for later from CodeRabbit's review of CSG #4**, with no tickets yet: alarms silent
  after a failed resume; the VPC origin when the load balancer is replaced; the Cognito
  secret when its client is recreated; the ECR lifecycle rule; a deploy publishing the client
  before the API rollout succeeds.
- **Still failing in CSG's repository:** the `iac.yml` plan jobs (they plan against a
  `staging` environment CSG does not have).
- **Not done:** CodeRabbit's "file is absent at this revision" comments on CSG #3 (they
  resolve when the stack merges); bringing `false-positives.md` up to date (ZAP ignores and
  Checkov report-only are still in place); SCRUM-212 itself has not been updated in Jira.
- None of this session's Focus PRs carry the `Spec: <story-id>#<section>` line the PR hook
  asks for; SCRUM-212 has no spec.
