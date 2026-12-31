---
description: Use when asked to review, approve, or merge Dependabot pull requests (labelled dependencies), or to clear the weekly dependency-update queue
---

# Merge Dependabot pull requests

Approve and squash-merge every open Dependabot PR that shows no regression.
Comment on each minor or major bump with what changed and whether it
affects this project, and on each PR that cannot merge with why.

Argument (optional): PR numbers to limit the run to.

## Ground rules

- Act only on PRs whose author is `app/dependabot`, never on one a person
  opened.
- If `gh`'s active account cannot see this repo, prefix each `gh` command
  with `GH_TOKEN=$(gh auth token -u <account>)`. Never run `gh auth switch`.
- Running this command is the user's request to post its comments,
  approvals, and `@dependabot` commands under their name. Don't ask again
  for each one.
- Check every claim in a comment before posting it. Read the workflow
  before saying a job exercised something; starting a service is not using
  it. Read the code around a grep match before calling it a feature. Leave
  out anything you can't confirm.

## Steps

1. **List the PRs:** `gh pr list --label dependencies --state open --json
   number,title,author,headRefOid,mergeable`.

2. **Skip what an earlier run did.** Read the PR's comments and body
   (`gh pr view <n> --json comments,body`). If a bump comment is there,
   don't post another one; edit it (`gh api -X PATCH
   repos/{owner}/{repo}/issues/comments/<id> -F body=@<file>`) only if
   the analysis has changed. If a rebase was requested or is in progress,
   wait (step 6).

3. **Check that the PR can merge.** `mergeable` must be `MERGEABLE`, and
   every check in `gh pr checks <n>` must have passed on the current head.
   - Conflicting: comment `@dependabot rebase` and wait.
   - Pending: wait.
   - Failed: it does not merge (step 8).

4. **Classify each bump.** For a grouped PR, classify each package in the
   body's table separately. Patch bumps need no comment. Minor and major
   bumps get one. Treat a `0.x` minor bump, such as uv's, as major.

5. **Research each minor and major bump.** Start with the release notes in
   the PR body, then check what applies:
   - **Where it runs** (`gh pr diff <n> --name-only`):
     - `engineering/mocks/**` runs only locally and in CI.
     - For `engineering/api/Dockerfile`, confirm in the `Image scan and
       SBOM` job log that CI built the image. e2e runs the API under
       uvicorn, not the image, so a gunicorn bump needs a local image smoke
       test against `/health`.
   - **Peer dependencies:** `npm view <pkg>@<new> peerDependencies`. If a
     plugin needs a newer major version of its host than `package.json`
     holds, the PR does not merge.
   - **Lint plugins:** find the preset `engineering/client/eslint.config.mjs`
     extends, then diff the rules the two versions set. `<ns>` is the rule
     prefix, for example `storybook`:

     ```bash
     D=<scratch>/<pkg>; rm -rf $D; mkdir -p $D/old $D/new
     (cd $D/old && npm pack <pkg>@<old> -q && tar xzf *.tgz)
     (cd $D/new && npm pack <pkg>@<new> -q && tar xzf *.tgz)
     diff <(grep -ohrE '"<ns>/[a-z-]+": *"(error|warn|off)"' $D/old/package | sort -u) \
          <(grep -ohrE '"<ns>/[a-z-]+": *"(error|warn|off)"' $D/new/package | sort -u)
     ```

     Name only the new rules that are in our preset. A green `lint` check
     on the current head shows the code already meets them.
   - **Code that uses it:** grep `engineering/client/src` for npm packages,
     and `engineering/api/licensing_api` and `engineering/api/staff_cli`
     for Python packages, for each API the notes say changed.
   - **Deliberate holds:** if `.github/dependabot.yml` holds this major
     back, the PR does not merge (step 8).

6. **Wait** with one background command. It polls every 30 seconds for up
   to 30 minutes, and exits once all of these hold:
   - the head SHA has changed, if you asked for a rebase;
   - the PR is `MERGEABLE`;
   - all the checks are back and none is pending.

   Work on the other PRs meanwhile. If it times out, leave the PR
   unapproved and report it as waiting.

7. **Comment, approve, merge:** `gh pr comment <n> --body-file <file>`,
   then `gh pr review <n> --approve`, then `gh pr merge <n> --squash`.
   - **Comment shape:**

     ```markdown
     **<Minor|Major> bump: <pkg> <old> → <new> (<client | API image | local mock | CI>)**

     **What changed:** <the changes that matter; one bullet per package in a group>

     **Effect on the project:** <None | what must change>, because <the evidence>.
     ```

   - **After a rebase:** read the title again before approving, because
     Dependabot may have moved the PR to a newer version. If it has,
     research the new version and edit the comment.
   - **PRs that change the same lockfile:** merge the grouped PR first,
     then each major. After each merge, rebase the next PR and wait before
     merging it.

8. **When a PR cannot merge**, don't approve it. Comment on why and what
   would unblock it:

   | Cause | Comment |
   |---|---|
   | A check failed | The check and the error from its log |
   | It needs code changes | The change and the files it touches; offer a Jira ticket |
   | A peer dependency isn't met | The package and version it needs |
   | `dependabot.yml` holds it | The reason given there |
   | Dependabot can't rebase it | That the conflict needs a manual fix |

9. **Report** in a table: each PR, its bump, and its outcome (merged,
   blocked and why, or still waiting).
