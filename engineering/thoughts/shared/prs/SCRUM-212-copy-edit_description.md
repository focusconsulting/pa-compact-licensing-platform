## Summary

Turns on the team's [copy-edit plugin](https://github.com/focusconsulting/copy-edit-skill) for everyone who opens this repository, and makes `/copy-editor:copy-edit` the step before a commit. The plugin applies the same rule as Principle XI ("say only what the artifact itself cannot") to the prose in a diff and never touches code.

Stacked on #261.

## Related

- Jira: SCRUM-212

## Changes

- `.claude/settings.json`: adds the plugin's marketplace and enables `copy-editor@copy-edit-skill`, as its README describes, and allows the skill.
- `.claude/copy-edit.toml`: a sweep leaves `product/` and `engineering/thoughts/` alone unless asked.
- `AGENTS.md`: "Prose discipline" says to run it before committing, and the skills table lists it.

## Checklist

- [x] `pre-commit` passes
- [x] No engineering code changed
- [ ] Not run end to end here: the plugin loads from project settings when a session starts, so it has not been exercised in this repository yet. It needs Claude Code 2.1.275 or later and Python 3.11 or later.

## Notes for Reviewers

The plugin and the reviewer guidance in #261 do different jobs. The plugin decides which prose stays; the guidance asks that what stays be in plain language. `AGENTS.md` tells whoever judges the plugin's findings to reword a replacement that is not. The plugin has no way to load a repository's own additions to its standard, so that step is a person's or the session's judgement.
