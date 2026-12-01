## Summary

CSG's technical lead has now reviewed two deliveries (their pull requests 3 and 4), and most of his comments are of a few kinds: prose that was not in plain language, detail a README did not need, references he could not open, and content that was ours rather than theirs. This writes those down where agents and people read them before writing, adds a command that reviews a change the way he will, and turns on the team's copy-edit plugin as the step before a commit.

## Related

- Jira: SCRUM-212

## Changes

- `AGENTS.md`: a new "Writing for the client's reviewer" section under "Prose discipline", with rules for comments, for READMEs and docs, and the code items from CSG's review guide. The skills table lists `/csg-review` and `/deliver`.
- `.claude/commands/csg-review.md`: reads CSG's current guide and his open comments, reads the change with his questions, and reports each finding with a suggested rewrite. It changes nothing unless asked.
- `.claude/commands/deliver.md`: points at `/csg-review` in its review step.
- `.claude/settings.json`: adds the marketplace for the team's [copy-edit plugin](https://github.com/focusconsulting/copy-edit-skill) and enables `copy-editor@copy-edit-skill` for everyone who opens the repository, as its README describes, and allows the skill.
- `.claude/copy-edit.toml`: a copy-edit sweep leaves `product/` and `engineering/thoughts/` alone unless asked.
- `AGENTS.md`: "Prose discipline" says to run `/copy-editor:copy-edit` before committing. The plugin decides which prose stays; the reviewer rules decide how what stays is worded.

## Checklist

- [x] `pre-commit` passes (markdownlint)
- [x] No engineering code changed
- [ ] The copy-edit plugin has not been run here: it loads from project settings when a session starts. It needs Claude Code 2.1.275 or later and Python 3.11 or later.

## Notes for Reviewers

- The rules are drawn from 35 comments on two pull requests, both mostly tooling, docs, and infrastructure. He has not yet reviewed API or client code, so the code items come from CSG's guide, not from what he has actually raised.
- "Compact rule citations stay" records the position taken in the reply on `audit.tf`; he has not answered it.
- The section tightens how Principle XI is applied but does not amend the constitution. If these rules should bind, the constitution is where they belong, and it is also delivered to CSG.
