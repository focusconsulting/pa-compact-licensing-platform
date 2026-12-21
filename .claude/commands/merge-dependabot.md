---
description: Use when asked to review, approve, or merge Dependabot pull requests (labelled dependencies), or to clear the weekly dependency-update queue
---

# Merge Dependabot pull requests

Approve and squash-merge every open Dependabot PR that shows no regression.
On each minor or major bump, comment on what changed and whether it affects
this project. On each PR that cannot merge, comment on why.

Argument (optional): PR numbers to limit the run to. Default: every open PR
labelled `dependencies` whose author is `app/dependabot`.

## Ground rules

- **Only Dependabot's PRs.** Never approve a PR a person opened, even one
  labelled `dependencies`.
- **The `gh` account.** If `gh`'s active account cannot see this repo, prefix
  every `gh` command with `GH_TOKEN=$(gh auth token -u <account>)` for the
  account that can. Never run `gh auth switch`. Plain `git` needs nothing.
- **Run `gh` from the repo root.** `gh api repos/{owner}/{repo}/...` resolves
  the placeholders from the current directory, so start each command with
  `cd <repo root> &&` if the shell's directory may have moved.
- **Comments go out under the user's name, and running this command is the
  user's request to post them.** For this command, that replaces any
  standing preference to approve each comment before it is posted. Post the
  comments, approvals, and `@dependabot` commands without asking again.
- **Every claim in a comment is checked**, and checked in context:
  - Before you write "job X exercises Y", read the workflow that proves it.
  - Before you write "the package adds Z", read the lines around the match.
    A string found in a bundle may be an error message, not a feature.
  - If you can't confirm a claim, leave it out.
- **Main's rules:** one approving review, and the branch need not be up to
  date. Check that these still hold:
  `gh api repos/{owner}/{repo}/branches/main/protection -q '{strict: .required_status_checks.strict, reviews: .required_pull_request_reviews.required_approving_review_count}'`

## Steps

1. **List the PRs.**

   ```bash
   gh pr list --label dependencies --state open \
     --json number,title,author,headRefName,headRefOid,mergeable,mergeStateStatus --limit 100
   ```

   Drop any whose `author.login` is not `app/dependabot`.

2. **Look at what an earlier run already did.** This command may run again
   on a PR it has already handled.

   ```bash
   gh pr view <n> --json comments,reviews,body \
     -q '{comments: [.comments[].body[0:80]], reviews: [.reviews[].state], rebasing: (.body | test("Dependabot is rebasing"))}'
   ```

   - If a bump comment is already there, don't post another one. Edit it
     only if the analysis has changed:
     `gh api -X PATCH repos/{owner}/{repo}/issues/comments/<id> -F body=@<file>`.
   - If an `@dependabot rebase` request is there, or the body says Dependabot
     is rebasing, don't ask again. Wait (step 6).

3. **Check that the PR can merge as it stands.** All three must hold:
   - `mergeable` is `MERGEABLE`. If it is `CONFLICTING`, comment
     `@dependabot rebase` (unless step 2 found one) and wait (step 6). A PR
     can conflict with main even when no other PR in this run touches the
     same files.
   - Every check passes (`gh pr checks <n>`). Pending means wait (step 6).
     Failed means the PR does not merge (step 8).
   - The checks ran on the current head. `gh pr checks` reports on
     `headRefOid`. After a rebase, wait for the new checks; the old ones
     don't count.

4. **Classify each bump** from the title, or from the table in the body for
   a grouped PR. Classify each package in a group separately.

   | Change | Class |
   |---|---|
   | `x.y.Z` | patch: no comment needed |
   | `x.Y.z` | minor: comment |
   | `X.y.z` | major: comment |
   | `0.Y.z` (pre-1.0, such as uv) | major in practice, since its minor releases may break things: comment |
   | Docker tag or Action SHA | classify by the version in the tag or the `# vX.Y.Z` comment |

5. **Research each minor and major bump.** Read the release notes in the PR
   body (`gh pr view <n> --json body -q .body`), then check the points below
   that apply. `npm` prints `Unknown user config "minimum-release-age"`
   warnings from `.npmrc`; they are harmless.

   - **Where it runs.** Find each file the diff changes (`gh pr diff <n>
     --name-only`) and see what it feeds:
     - `engineering/mocks/**` is local and CI only, never deployed.
     - `engineering/api/Dockerfile` is the deployed API image. Confirm the
       `Image scan and SBOM` job built it with the new version. Take the job
       ID from the end of that check's URL in `gh pr checks <n> --json
       name,link`, then read `gh run view --job <id> --log`. The e2e job runs
       the API under plain `uvicorn`, not the image, so a bump to a server the
       image runs (such as gunicorn) needs a local smoke test: build the
       image, start it, and request `/health`.
     - `.github/workflows/**` actions are pinned by SHA. Check that each
       comment's version matches the release.
   - **Peer dependencies.** `npm view <pkg>@<new> peerDependencies`. If a
     plugin needs a newer major version of its host than `package.json`
     holds, the PR does not merge.
   - **Lint plugins.** A major bump can add rules to the preset this repo
     extends. First find which preset `engineering/client/eslint.config.mjs`
     uses. Then compare the published packages. `<ns>` is the plugin's rule
     namespace (`storybook` for `eslint-plugin-storybook`):

     ```bash
     D=<scratch dir>/<pkg>; rm -rf $D; mkdir -p $D/old $D/new
     (cd $D/old && npm pack <pkg>@<old> -q && tar xzf *.tgz)
     (cd $D/new && npm pack <pkg>@<new> -q && tar xzf *.tgz)
     ls $D/new/package   # find the entry file; dist/index.js is common, not universal
     diff <(grep -ohE '"<ns>/[a-z-]+": *"(error|warn|off)"' -r $D/old/package | sort -u) \
          <(grep -ohE '"<ns>/[a-z-]+": *"(error|warn|off)"' -r $D/new/package | sort -u)
     ```

     For each rule that was added or changed, open the entry file and check
     that it sits in the preset this repo uses. The comment names only
     those rules. A passing `lint` job on the current head shows that the
     code already meets them.
   - **APIs this repo uses.** Grep for each function the release notes name
     as changed or fixed: `engineering/client/src` for npm packages, and
     `engineering/api/licensing_api` and `engineering/api/staff_cli` for
     Python packages. Say in the comment which files use it.
   - **Deliberate holds.** `.github/dependabot.yml` lists majors held back
     on purpose, each with its reason. A PR for one of them does not merge
     (step 8).

6. **Waiting** (on a rebase or on CI). Run one background command that polls
   every 30 seconds for up to 30 minutes, and exits when every condition
   holds:
   - `headRefOid` differs from the SHA recorded before the rebase, if one
     was requested;
   - `mergeable` is `MERGEABLE`;
   - `gh pr checks` lists at least as many checks as the PR had before;
   - none of them is pending.

   Carry on with the other PRs while it runs. If it times out, or the
   session must end first, leave the PR unapproved and list it in the
   report as waiting.

7. **Comment, approve, and merge.**

   ```bash
   gh pr comment <n> --body-file <scratch>/<n>.md   # minor and major only, once (step 2)
   gh pr review <n> --approve
   gh pr merge <n> --squash
   ```

   The comment may go out before a rebase finishes, since the analysis
   rarely depends on the base. Approve and merge only once step 3 holds on
   the current head. A rebase can also move the PR to a newer release, so
   read the title again before approving. If the version or the analysis
   has changed, research the new version (step 5) and edit the comment
   (step 2).

   Write the comment in plain language, in this shape. Every part is
   required:

   ```markdown
   **<Minor|Major> bump: <pkg> <old> → <new> (<where it is used: client, API image, local mock, CI>)**

   **What changed:** <the changes that matter, from the release notes or the package diff>

   **Effect on the project:** <None | what has to change>, because <the
   evidence: the CI jobs that ran it, files that use the API, peer ranges>.
   ```

   For a grouped PR, write one bullet per minor or major package under
   "What changed".

   **PRs that change the same lockfile conflict** (two `engineering/client`
   PRs, for example). Merge the grouped minor-and-patch PR first, then each
   major on its own. After each merge, comment `@dependabot rebase` on the
   next PR and wait (step 6) before merging it.

8. **When a PR cannot merge**, do not approve it. Comment on why, and on
   what would unblock it:

   | Cause | Comment |
   |---|---|
   | A failed check | Name the check and the error from its log |
   | It needs code changes (a breaking API change, a new lint rule that fails) | The change needed and the files it touches; offer a Jira ticket for it |
   | A peer dependency isn't met | The package and version it needs |
   | It's held in `dependabot.yml` | The reason given there; suggest `@dependabot ignore this major version` |
   | Dependabot says it can't rebase | That the conflict needs a manual fix |

9. **Report** to the user in a table: each PR, its bump, what was done
   (merged, commented, blocked and why), and anything still waiting.

## Common mistakes

- Merging a second PR that changes the same lockfile before Dependabot has
  rebased it.
- Treating green checks as enough on a PR that is `CONFLICTING`, or whose
  checks ran on a head that has since been rebased.
- Treating a `0.x` minor bump as safe.
- Saying a CI job exercised something without reading the workflow.
  `api.yml` and `e2e.yml` start the services with `docker compose up --wait
  --build`. That shows a mock starts, not that a test uses it.
- Reporting a feature from a grep match without reading its context.
- Posting a second bump comment or rebase request on a PR an earlier run
  handled.
