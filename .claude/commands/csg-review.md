---
description: Review a change the way the client's reviewer will, before it is delivered
---

# Review as CSG will

CSG's technical lead reviews every delivery to `csg-org/pa-compact-data-system`
line by line. This command finds what he would comment on while it can still be
fixed here. It reports; it changes nothing unless asked.

Argument: what to review. A path, a branch or commit range in this repo
(default: `origin/main...HEAD`), or a delivery branch in a clone of the client
repo.

## 1. Read what he reads by

- "Writing for the client's reviewer" in `AGENTS.md`.
- CSG's guide, which changes: `gh api "repos/csg-org/pa-compact-data-system/contents/docs/CODE_REVIEW.md" --jq .content | base64 -d`,
  adding `?ref=how-we-work-docs` to the path while their pull request 1 is open.
- His open comments on the area, so nothing already raised is delivered again:
  `gh api --paginate repos/csg-org/pa-compact-data-system/pulls/<n>/comments`.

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

For code, apply his guide's list. The items most likely to draw a comment:

- New or changed code without a test, or a test that asserts nothing useful.
- A test name that is a method name, or that a non-developer could not read.
- An `and` or `or` whose two sides are not both exercised.
- A function with cyclomatic complexity above 10, nesting above 5, or more than
  25 lines. Measure; do not estimate.
- A name that needs its comment to be understood.
- Duplication that a shared function would remove.
- Commented-out code, or a linter exception with no reason.
- A public function or endpoint without documentation.
- A secret, account name, private host name, or endpoint.

## 3. Report

List findings in file order, most of them one line:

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
