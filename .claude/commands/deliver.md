---
description: Build or rebuild a delivery branch for the client repo, and review it for Focus-specific content before it is pushed
---

# Deliver to the client repo

The client reviews and accepts work in `csg-org/pa-compact-data-system`. Each
delivery is one snapshot commit of an area's paths, built by
`scripts/deliver/deliver.sh`. No change is ever made in the client repo by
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

`<base>` is the client's `main`, or the branch below this one in the stack, for
a new branch. For a branch already under review, `<base>` and `<branch>` are
both that branch, so the delivery is a new commit on top: CSG's reviewer asked
for new commits, not overwritten ones, so that he can see what changed since
he last read it. Never force-push a delivery branch, and leave an approved pull
request's branch alone.

The script stops, before touching the clone, when a delivered file matches
`scripts/deliver/focus-specific.txt`, and when the client's copy of an area has
drifted from its last delivery. Do not work around either:

- A match is fixed in this repo, in its own PR, and delivered after it merges.
  Add a path to `exclude.txt` only when the file has no business in the client
  repo at all.
- Drift means someone changed the client repo directly. Bring the change into
  this repo first.

When the script says "nothing to deliver", the branch already holds the area as
it is at that commit, and no commit is made.

### A stack of branches

Work up the stack from the lowest branch that changes. For each branch above
it: merge the branch below (`git merge --no-ff delivery/<below>`), then run the
script, so that each pull request still shows only its own area.

An area may be everything delivered so far, as the newest branch of a stack is
when it carries work that touches every area. Its paths overlap the areas
below it, so merging the branch below would mix two versions of the same
files. For such a branch, run the script first, then record the merge without
taking anything from it (`git merge -s ours delivery/<below>`): its own
delivery already holds those changes.

Deliver every branch of a stack from sources that agree with each other. The
branches under review hold older code than `main`, so a fix is cherry-picked
onto a `delivery-source/...` branch cut from what the client has, tested
there, and delivered from that branch, not from a newer `main` that would put
unrelated work into pull requests already under review.

### Check the result

The lists name some files one by one. A file that was added or renamed is left
out until its new path is in a list, and a renamed file's old path stays in
the list so that the old file is removed. After building, compare the branch
with the source, file by file:

```bash
diff <(git -C <this-repo> ls-tree -r <commit> -- <the area's paths> | sort) \
     <(git -C <client-clone> ls-tree -r <branch> -- <the area's paths> | sort)
```

Only the paths in `exclude.txt` should differ.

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
push it (`git push`, never with `--force`). Pushing to the client
repo is the user's call each time. PR descriptions there are one to three
sentences on the changeset.
