## Summary

Prepares the two API layers CSG has not reviewed yet (data model and runtime, their pull requests 5 and 6) for redelivery. Comments, docstrings, and SQL comments no longer cite our backlog, tickets, epics, or flow documents, and the ones a developer new to the project could not follow are reworded in plain language. No behaviour changes.

## Related

- Jira: SCRUM-212
- The writing rules applied are in #261

## How it was done

Five read-only reviewers each read a group of files in full against the rules in #261 and returned 215 findings with exact replacement text (154 references, 61 rewordings). Each finding was read before it was applied; seven were reworded where the proposed text asserted something the code did not show.

## Changes

- **Application code** (`licensing_api/`, 45 files): references removed, and comments such as "Two Workers never send the same one (`SKIP LOCKED`)" say what happens instead. "SQL" is spelled out where it meant the state of qualifying license.
- **Migrations** (15 files): `--` comments only. See the exception below.
- **Tests and tooling** (26 files): docstrings and comments; four explanatory strings in `test_event_catalogue.py`, which the test does not compare; two Jinja comments in an email template, which do not render.
- **Generated**: four model docstrings are published as schema descriptions, so `openapi.json` is regenerated with `just openapi`, and `engineering/client/src/api/schema.d.ts` carries the same four changes.
- **Local administrator logins**: the four teammates' addresses in `seed/users.sql` and the Cognito mock's user data are replaced with `alex.admin@example.org`, `blair.admin@example.org`, `casey.admin@example.org`, and `devon.admin@example.org`, with the same password. The end-to-end fixture and sign-in spec, and one API test, use the new first account. Anyone with a local stack runs `just infra` and `just seed` again to get them.
- ADR references, compact rule citations, and constitution references are unchanged.

## Exception to Principle XIV

Applied migration files are edited, in comments only. No statement, identifier, or literal changes, and no file is renamed. yoyo identifies a migration by its file name, not its contents (`get_migration_hash(migration_id)`), so no database sees a difference. The alternative was to deliver backlog numbers to the client in every migration.

## How to Test

```bash
cd engineering/api && just lint && just test-coverage
```

## Checklist

- [x] `just lint` passes (ruff, format, pyright)
- [x] `just test-coverage`: 607 passed, 100% line and branch coverage
- [x] `pre-commit` passes
- [ ] `schema.d.ts` was edited by hand to match, because `pnpm` would not run in this worktree; the client workflow's `pnpm generate` and diff will confirm it
- [ ] Over the 600-line guide if comment lines count: about 550 lines changed, all prose

## Notes for Reviewers

- **Comments the reviewers thought wrong, not unclear, and left alone:** `.env.example` names environments `DEV, TEST, or PROD` where `config.py` accepts `LOCAL_DEV`, `STAGING`, `PROD`; `tests/test_model_schema.py` mentions a `test` table no migration creates; `storage.py` says S3 answers 404 for a missing key without `s3:ListBucket`; `tests/test_events.py` cites ADR-0009 where ADR-0012 looks right.
- Still carrying references, outside these two layers: the routes layer (for example `Q-06` in a route model's description) and the client.
