---
date: 2026-12-14T14:10:00-05:00
git_commit: f4ca4de662fdbcfb6fa35bcd3d8a78ca929e28f9
branch: feature/SCRUM-117-review-form
repository: pa-compact-licensing-platform
task_id: SCRUM-117
status: handoff
---

# Handoff: SCRUM-117 eligibility review, Phases 10 and 14 left

## Task(s)

Build the state staff's review of a PA's application to join the compact, as stacked pull requests.

- **Completed**: every API part and every client page but one. Sixteen pull requests are open, pushed, and unreviewed.
- **In Progress**: nothing. The working tree is clean of tracked changes.
- **Planned**: Phase 10 (staff enter a license the state has no record of) and Phase 14 (the Playwright spec and the last docs). Each waits on a decision, listed under Action Items.

SCRUM-117 is In Progress. Leave it there until the last pull request opens.

## Critical References

- `engineering/thoughts/shared/plans/cross-cutting/2026-12-14-SCRUM-117-eligibility-review.md`: the plan. Its Status table lists every part.
- `engineering/docs/eligibility-review.md`: every staff route and refusal.
- `engineering/client/src/app/applications/` and `src/app/practitioners/record/`: the pages.

## Recent Changes

The stack, each on the one before: #302 → #319 → #320 → #321 → #322 → #323 → #324 → #325 → #326 → #327 → #330 → #331 → #332 → #334 → #336 → #339.

| Part | Pull request | What it is |
|---|---|---|
| 3 | #322 | API: ask a PA for more information |
| 4 | #323 | API: the NCCPA lookup, `credential_lookups` |
| 5 | #324 | API: the FSMB lookup |
| 6 | #325 | API: record the decision |
| 6b | #326 | The three emails' wording |
| 7 | #327 | API: a PA's record and history |
| 8 | #330 | Client: the list to review and the decided list |
| 9a | #331 | Client: the application page (license, requirements, personal information) |
| 9b | #332 | Client: statements, request thread, NCCPA and FSMB results |
| 12 | #334 | Client: ask for more information, and the case gains `answer_by_if_asked` |
| 13 | #336 | Client: a PA's record |
| 11 | #339 | Client: the review form |

Follow-up tickets SCRUM-246 to SCRUM-250 are created and linked to SCRUM-117.

## Learnings

- **The client pages were checked in a browser against the real API**: the list, the application, a request sent, a PA's record, and an eligible decision recorded. Not seen in a browser: the empty list, the missing-license and differing-date warnings, the earlier-decision note, NCCPA's and FSMB's results (the demo seed writes no lookups), a not-eligible decision, and the document upload. All are covered by tests.
- **Running the app locally beside another project**: port 8000 was in use, so the API ran on 8010 (`COGNITO_REQUIRE_MFA=false uv run uvicorn licensing_api.__main__:app --env-file .env --port 8010`) and the client on 3200 (`NEXT_PUBLIC_API_BASE_URL=http://localhost:8010 pnpm exec next dev -p 3200`). The local `.env` lacks `COGNITO_REQUIRE_MFA='false'`, which `.env.example` has; without it every local sign-in is refused with 401.
- **`pnpm build` and the coverage total fail locally only because of the untracked `src/app/application/received/Receipt.tsx`**, which is not part of this work. Stage files by name: `git add engineering/client/src` picks up that file and `remembered.ts`.
- **Reading a Figma frame cheaply**: `get_screenshot` with `maxDimension` 3000, download, crop with `sips -c <height> <width> --cropOffset <y> <x>`, and read the crop. A whole frame through `get_design_context` or `get_metadata` is 7,000 to 30,000 tokens. A modal layer does not render in a frame's screenshot; read it with `get_design_context` on its own node.
- **A test that opens the confirmation dialog must give elements a size** (`vi.spyOn(Element.prototype, "getClientRects")`), as `StatesTable.test.tsx` and `ReviewForm.test.tsx` do.
- **A layout that sets a title hides the root title template from the pages under it.** `applications/layout.tsx` and `case/layout.tsx` repeat the template.
- **A link inside `AlertBanner` is a `span`**, because the alert wraps its text in a paragraph.
- **The 600-line limit bit once**: the application page was 906 lines and was split into 9a and 9b.

## Artifacts

- The plan, and `engineering/thoughts/shared/prs/SCRUM-117-part-*_description.md` (local, not committed)
- Client: `src/app/applications/{page,ListPage,useStateApplications}.tsx`, `decided/page.tsx`, `case/{page,CaseView,CaseNotices,CaseSections,LicenseDetails,ReviewForm,useApplicationCase}.tsx`, `case/request/page.tsx`, `src/app/practitioners/record/{page,RecordSummary}.tsx`, `src/components/{LicenseComparisonTable,InformationRequestThread}.tsx`, `src/lib/{applicationReview,practitionerRecord,reviewNotice,useRecordFromAddress}.ts`, `src/i18n/en/review.json`, `src/tests/{applicationReview,practitionerRecord,staff}.ts(x)`
- API: as the earlier handoff lists, plus `answer_by_if_asked` in `routes/application_review.py`

## Action Items & Next Steps

1. [ ] **Phase 10 needs a decision.** `PUT /states/{st}/qualifying-licenses` requires `status_effective_on`, and the planned form (number, status, issue date, expiration date, unrestricted) does not ask for it. Either the form gains a "status as of" date, or the API takes the issue date for it. Then build `case/LicenseEntryForm.tsx` under the missing-license warning.
2. [ ] **Phase 14's spec needs three decisions.**
   - CI's end-to-end job starts the API and no Worker (`.github/workflows/e2e.yml`), so "eligible from an FSMB license" cannot run there unless the job starts one.
   - The specs run in parallel and `pa-dashboard.spec.ts` reads the demo seed's Sam, Ira, Ari, and Dee, so a spec that decides or asks must have PAs of its own in `seed/demo.py`, `docs/demo.md`, and the Cognito mock.
   - "Staff enter a license, then approve" needs Phase 10.
3. [ ] Phase 14's docs: FLOW-02's review-actions table (`product/context/flows/02-sql-eligibility-verification.md`) and the Worker's calls to NCCPA and FSMB in `engineering/docs/architecture.md`. The other docs the plan lists were updated with their parts.
4. [ ] When a review lands on any part, fix in the branch it names and merge upward through the stack.

## Other Notes

- **For the CTO to confirm**, each noted on its pull request:
  - #326: the state's new-application email names the PA, which `notifications.md` said no email to a state does; the doc now states the exception.
  - #326: the not-eligible email keeps the reason, which frame C7n does not draw. #336's summary box adds it too.
  - #325: a PA could have seen a state's document attached to their application; the filter is added with the first thing that attaches one.
  - #331: the application's status tag reads "Under review" where C4 draws "Submitted".
  - #339: C5n's dialog words follow C5's and C6n's, because that frame's dialog layer could not be read.
- **The `e2e` check fails on every part** for `state-settings.spec.ts`, "The Commission adds a member state and makes it live", as on #302. Every other check passes on the parts whose runs have finished; #339's run had not finished at handoff.
- **The Docker services are running** with freshly reset data: the users seed and the demo seed, plus one eligible decision on "Sam Submitted" made while testing.
- **Nothing of this session is left running**: the API on 8010 and the client on 3200 were stopped.
