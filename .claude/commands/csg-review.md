---
description: Review a change the way the client's reviewer will, before it is delivered
---

# Review as CSG will

CSG's technical lead reviews every delivery to `csg-org/pa-compact-data-system`
line by line. This command holds a change to his standard before its pull
request opens here, so that what reaches him has already been through it. It
reports; it changes nothing unless asked.

Argument: what to review. A path, or a branch or commit range in this repo
(default: `origin/main...HEAD`). It needs no pull request and no earlier review
of the area: the examples below are the standard.

## 1. Read what he reads by

- "Writing for the client's reviewer" in `AGENTS.md`.
- CSG's guide, which changes: `gh api "repos/csg-org/pa-compact-data-system/contents/docs/CODE_REVIEW.md" --jq .content | base64 -d`,
  adding `?ref=how-we-work-docs` to the path while their pull request 1 is open.

He comments on one instance and expects every other instance to be fixed:
"treat my comments on naming / documentation as general comments that may apply
to lines of code that I didn't directly comment on." So each example below
stands for a kind of problem, to be found wherever it occurs in the change.

## 2. Read every changed line as he does

He is a developer new to the project, without our backlog, ADRs, or history,
who intends to deploy the code in his own AWS account. For each comment,
docstring, and paragraph of documentation, ask:

- **"What does this mean?"** Would he ask it? This is a test of plain
  language, not of length. A sentence fails when it uses our shorthand or a
  term of art in place of saying what happens, when its subject is implied, or
  when it only makes sense to someone who knows what was there before.
- **"Do I have what I need to understand this?"** A comment may point to a
  file that is delivered and leave the detail there. It fails when it only
  makes sense with a document the client does not have: an ADR, the backlog, a
  spec, or anything under `engineering/thoughts/`.
- **"Does this help me?"** He asks for a sentence or section to be dropped when
  it gives mechanics a README does not need, restates the code, or explains
  why something he never wondered about was not done.
- **"Why not the obvious alternative?"** Where a design choice has one, the
  reason should already be there in a clause.
- **"Can I follow this?"** Every reference resolves in the client repo, every
  documented command runs without our accounts or tools, and steps appear in
  the order they are run.
- **"Is this ours or theirs?"** Nothing names Focus, our accounts, or our
  tracker. Licence, security policy, and anything else that speaks for the
  Commission or CSG is theirs to word.
- **"Does this belong in a public repo?"** Editor settings, decision records,
  and product working documents do not.

For code, apply his guide's list. Most of his comments on code are on names
and tests, not on logic. Each example below is one he raised, with the form he
asked for, or where he only asked a question, one that answers it.

### Names

These hold in source and tests alike, private helpers and constants included.

A function name says what it does and to what:

| He was shown | Clearer |
|---|---|
| `write` in `audit_log.py` | a name that says what is written and where, such as `write_audit_entry` |
| `attach` | `attach_document_to_owner` |
| `_out` | `_profile_response` |
| `_holds` | `_holds_license_or_privilege_in_state` |
| `named` | `get_handler_by_name` |
| `practitioner` (a function) | `get_practitioner_recipient_from_id`, or `PractitionerRecipient.from_practitioner_id` |
| `states_holding` | `get_practitioner_states` |
| `_start`, `_set`, `_row`, `_events` in a test file | `_start_application`, `_set_application_fields`, `_fetch_application`, `_fetch_application_events` |
| `add_contacts` | `generate_test_contacts`, because nothing is added to anything |

A constant says what it holds:

| He was shown | Clearer |
|---|---|
| `_ME = '/api/me/applications'` | `_APPLICATIONS_ENDPOINT_PREFIX` |
| `_AT = datetime(...)` | a name for what the time is, such as `_SUBMITTED_AT` |
| `EFFECTIVE` | `EFFECTIVE_DATE` |
| `OPS` | `OPS_TEST_EMAIL` |
| `_PARTICIPATION` | a name that says these are attestation codes |

Test data is named for its role, so the reader does not look back at how it was
made:

| He was shown | He asked for |
|---|---|
| `{'reader': ..., 'admin': ...}` | `ks_state_staff`, `compact_admin` |
| cases `'theirs'`, `'attached'`, `'elsewhere'` | `someone_else`, `mine_but_attached`, `mine_but_different_state`, with a comment on what attached means |

A type is as narrow as it can be: `practitioner_id: Any` drew "shouldn't this be
`int`?", and a parameter that accepts `None` drew a question about what `None`
means.

### Test names

The name states the input and the result. A name that reads well but leaves
the result out fails:

| He was shown | He asked for |
|---|---|
| `test_a_pa_with_an_open_application_continues_it` | `test_reposting_an_existing_application_returns_409` |
| `test_the_license_expiry_is_a_date` | `test_license_expiry_rejects_nondate_string` |
| `test_a_privilege_number_finds_its_holder_in_either_case` | `test_a_privilege_number_search_is_case_insensitive` |
| `test_state_staff_upload_where_they_may_write` | `test_state_staff_can_only_upload_with_state_write_perm` |
| `test_attach_gives_a_document_to_its_owner_once` | `test_cannot_attach_document_once_already_attached` |
| `test_a_pa_uploads_20_mib_straight_to_storage` | the same with `_succeeds` |
| `test_a_document_waits_for_its_scan_and_is_not_rechecked_at_once` | `test_a_document_is_not_rechecked_until_due` |
| `test_an_unreachable_database_is_reported_not_raised` | `..._is_reported_not_reachable` |

Every word in the name is something the test does:

- `test_a_saved_step_survives_signing_out`: "Where do you sign out in this test?"
- `test_a_link_never_used_waits_until_the_timeout`: "I don't see anything about
  a timeout in this test."
- `test_a_closed_application_does_not_block_a_new_one`: "Where is the
  application set to closed?"
- `test_an_eligible_application_has_every_required_field`: "Unclear how this
  test tests what it says."

One behaviour for each test:

- `test_a_denial_names_its_reason_and_no_commission_email_goes_while_unset`:
  "Seems like this is testing two things?"
- `test_a_search_that_is_not_both_names_or_one_number_is_refused`: split, one
  of them `test_search_requires_first_and_last_name`.

A project term in a name is explained in a one-line docstring or replaced. He
asked what each of these meant: "verified field group", "expungement
transaction", "outside draft", "out of scope", "fails alone", "the start of a
version", "scheduled once per day", "mode and count and never its terms".

### Test bodies

- Compare the whole response or object. `assert body['data'][0]['entity_key']
  == 'KS'` on one line and `['reason']` on the next drew "can we do object
  comparisons?", and `assert len(body['details']) == 2` drew "let's assert the
  full thing".
- Leave a field out; do not hide it. `shown[0] | {'number': None} == shown[1] |
  {'number': None}` drew "feels silly to add it to both sides".
- A refusal is tested beside the case that is allowed. A test that a PA cannot
  change a verified field drew "should these confirm that a state admin can?",
  and a test that a denial needs a reason drew "should it also assert the
  query is accepted with one?"
- A refusal asserts the body as well as the status code. A lone `assert
  response.status_code == 403` does not show that nothing else came back.
- What the assertion depends on is set up where the reader can see it. He
  asked "where is the state set to KS?" and "where is the start date set?"
  when a helper's default set it.
- A number is exact or has a comment. `assert elapsed < 2` drew "what does 2
  mean?", and `assert sum(results) >= 4` drew "shouldn't this be exactly 4?"
- An assertion sits beside the step it checks, not at the end of the test.
- A test whose point is not obvious has a comment saying what it protects. He
  wrote "what is this testing?" or "I'm confused by this test" on eight tests.
- Expect a question about a test that reads a document or another source
  file ("feels odd/foreign"), that measures speed ("shouldn't that be an alarm,
  not a test?"), that repeats what another test checks, or that is
  parametrised over one case.

### Docstrings and comments

- The first sentence says what the function or class does, then what it takes
  and returns. "The PA's correspondence email, or their sign-in email when
  they gave none", on a function that returns a recipient, drew "it says
  nothing of what the function takes as input, or what it returns."
- A docstring is no narrower than the code. A helper documented as "A
  KS-licensed PA with a privilege in OK; MO must never be told" only made a
  privilege.
- A sentence is complete: "return each queued (template, address, context)"
  drew "each queued what?"
- A name from elsewhere in the system is said in a few words where it is used.
  He asked what each of these was: `v_privilege_status` (a database view),
  the ADOT sidecar, EICAR, `SKIP LOCKED`, a Checkov rule ID.
- A claim says how it is kept. "Never hold an SSN" drew "how do you guarantee
  this?"
- A comment repeated on every class, or a module docstring on an
  `__init__.py`, is dropped.

### READMEs

- A one-file module needs no README: "the code is self-explanatory, and it's
  clear that it's for the local stack given it lives under `mocks/`."
- A README adds what the code and file layout do not show: what a developer
  must do to get the thing working, and how it differs from the real service.
  It does not describe other modules.

### Design questions

He asks these of any change, so the reason is in the code in one clause, or the
finding goes in the second list of the report:

- A route that does not follow REST conventions: one download endpoint for each
  kind of owner, or `/api/me/dashboard`, a path named for a screen.
- Anything that looks left over from an older version of the language or a
  library, such as `from __future__ import annotations`.
- Where logs, metrics, and traces end up.
- A response that tells a caller whether an account exists.
- Why a compute or storage choice was made over the obvious AWS alternative.
- A file he does not expect in a repository, such as a certificate.

### His guide's remaining items

- New or changed code without a test, or a test that asserts nothing useful.
- An `and` or `or` whose two sides are not both exercised.
- A function with cyclomatic complexity above 10, nesting above 5, or more than
  25 lines. Measure; do not estimate.
- Duplication that a shared function would remove.
- Commented-out code, or a linter exception with no reason.
- A public function or endpoint without documentation.
- A secret, account name, private host name, or endpoint.

### List the names; do not sample them

List every function, constant, and test name the change adds or renames, and
judge each against the tables above:

```bash
git diff -U0 origin/main...HEAD -- '*.py' | grep -E '^\+\s*(async )?def |^\+_?[A-Z][A-Z_]* = '
git diff -U0 origin/main...HEAD -- '*.ts' '*.tsx' | grep -E "^\+.*\b(function|const|it|test|describe)\b"
```

A file he would not open is held to the same standard as one he would.

## 3. Report

A kind of problem found in many places is reported once, with the count and
every location, so that it is fixed everywhere and not only where it was first
seen. Other findings are listed in file order, most of them one line:

```text
<path>:<line> — <the question he would ask, in his words>
  now:       <the text>
  suggested: <the rewrite, or "drop">
```

Then, separately:

- What he is likely to ask that only the team can answer, such as a design
  choice with no recorded reason.
- What cannot be judged from the diff, such as whether documented commands run
  in an account that is not ours.

He also says what he likes. Do not report those, and do not pad the list: a
change with nothing to ask about gets "nothing to raise".

## 4. Fix only when asked

Fixes are made in this repo, never in the client repo, and delivered with
`/deliver` after they merge.

## 5. Record a review made for a delivery

`scripts/deliver/deliver.sh` refuses to build an area until a review of it is
recorded. When the review was of an area about to be delivered, and its
findings have been reported, record it:

```bash
scripts/deliver/reviewed.sh record <this-repo> <commit> <lists>/<area>.txt
```

`<commit>` is the commit that was read. The record says the area was reviewed
as it is at that commit, not that nothing was found; whether to deliver with
findings open is the user's call. A fix that changes the area makes the record
lapse, so review the fix and record again.

## 6. When an area is already under his review

Before redelivering, read his comments on every delivery pull request, not only
the one for the area, so that nothing he has raised is delivered again:

```bash
for n in $(gh pr list -R csg-org/pa-compact-data-system --state all --json number --jq '.[].number'); do
  gh api --paginate "repos/csg-org/pa-compact-data-system/pulls/$n/comments" \
    --jq '.[] | select(.user.login == "jlkravitz") | "\(.path):\(.line // .original_line) \(.body)"'
done
```

A kind of problem he raises that has no example above is added to this file in
the same change.
