---
description: Build or rebuild a delivery branch for the client repo, and review it for Focus-specific content before it is pushed
---

# Deliver to the client repo

The client reviews and accepts work in `csg-org/pa-compact-data-system`. Each
delivery is one snapshot commit of an area's paths, built by
`scripts/deliver/deliver.sh`. Nothing is ever committed in the client repo by
hand: fix it here, merge it, and redeliver.

Arguments: the area (for example `02-infrastructure`) and, if not `origin/main`,
the commit to deliver.

## 1. Find where things stand

- `gh pr list --repo csg-org/pa-compact-data-system --state open` shows the
  delivery branches under review and what each is based on.
- Use a clone of the client repo outside this repository; ask where it is, or
  clone one into the scratchpad. Fetch it.
- The area's path list is a file named `<area>.txt`. The lists for the first
  eight areas are not kept in the repo; recover them from the commit before the
  one `git log --diff-filter=D -- scripts/deliver/areas` shows, into a
  directory outside the repo. Keep the other areas' lists beside the one you
  deliver: the script checks each for drift.
- Deliver only a commit that is on `main`.

## 2. Build the branch

```bash
scripts/deliver/deliver.sh <this-repo> <commit> <client-clone> <base> <branch> "<title>" <lists>/<area>.txt
```

`<base>` is the client's `main`, or the branch below this one in the stack.

The script stops, before touching the clone, when a delivered file matches
`scripts/deliver/focus-specific.txt`, and when the client's copy of an area has
drifted from its last delivery. Do not work around either:

- A match is fixed in this repo, in its own PR, and delivered after it merges.
  Add a path to `exclude.txt` only when the file has no business in the client
  repo at all.
- Drift means someone changed the client repo directly. Bring the change into
  this repo first.

When only a lower layer of a stack changes, rebuild that layer and cherry-pick
the upper layers' commits onto it unchanged. Rebuilding the upper layers from a
newer `main` would put unrelated work into PRs already under review.

## 3. Read the diff for what the patterns miss

Run `/csg-review` on the branch as well: it reads the same diff for what the
client's reviewer will ask about.

The pattern list catches names. Read `git -C <client-clone> diff <base>..<branch>`
for what only makes sense inside Focus:

- An assumption about how the AWS account is set up: a network, role, trail,
  bucket, or DNS zone that something outside the delivered code creates.
- A value that is ours: an account ID, ARN, host name, email address, Slack
  channel, or a URL of an environment we run.
- A link the client cannot open, or a path that is not delivered (`product/`
  other than the two flows, `engineering/adrs/`, `engineering/thoughts/`, `.claude/`).
- A reference to our process: a ticket, a backlog decision or question number,
  a teammate, our laptops or tools.
- A workflow that needs our secrets, variables, or environments to pass.

For each, say where it is and what the client would need instead. Fix it here
and rebuild; add a pattern to `focus-specific.txt` when a string would catch it
next time.

## 4. Report, then push only when told to

Show the branch's `--stat`, the review's findings, and the commands that would
push it (`git push`, or `gh stack submit` for a stack). Pushing to the client
repo is the user's call each time. PR descriptions there are one to three
sentences on the changeset.
