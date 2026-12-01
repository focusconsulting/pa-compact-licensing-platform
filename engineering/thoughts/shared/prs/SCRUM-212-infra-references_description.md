## Summary

Applies CSG's review of the infrastructure delivery (their pull request 4) to `engineering/infrastructure`. It removes citations the client cannot open (ADR numbers, backlog decision and question numbers), and rewords the comments and README sections their reviewer could not follow, in plain language.

## Related

- Jira: SCRUM-212
- Follows #259; the writing rules applied are in #261

## Changes

### References

- Comments, two alarm descriptions, the `justfile`, and the README no longer cite `ADR-nnnn`, `backlog Dn`, `F-nn`, or `Q-nn`. Compact rule citations stay.
- `scripts/deliver/focus-specific.txt` gains patterns for ADR numbers, `adrs/` paths, and backlog decision and question numbers.

### Comments

Reworded so each can be read by a developer new to the project. Every comment the reviewer asked about is covered, with others of the same kind:

- `waf.tf`, `worker.tf`, `scheduler.tf`, `documents.tf`, `headers.tf`, `kms.tf`, `rds.tf`, `ses.tf`, `secrets.tf`, `site_access.tf`, `alerting.tf`, `ecs.tf`, and the `justfile`.
- `scheduler.tf` now says why the jobs run as ECS tasks and not Lambda functions.
- `guardduty.tf` drops two sentences the reviewer asked to drop.

No resource changes in this part: comments only.

### README

- Commands: `ecr` appears before `app` in the command block, and the `app` plan shows the `image_tag` it needs.
- Deploying: the steps are a numbered list, followed by the three ways a deploy starts. The trigger table and the paragraph on GitHub Environment variables are gone.
- Pausing: the paragraph on how it works inside is gone.
- "Adding an environment" is now "Setting up a new environment", spelled out for a new AWS account, ending in commands.
- Prerequisites link each tool's own install page.

## How to Test

```bash
cd engineering/infrastructure && just check
```

## Checklist

- [x] `tofu fmt -check` and `tofu validate` pass on both components
- [x] `pre-commit` passes
- [x] No pattern in `focus-specific.txt` matches under `engineering/infrastructure` (outside `environments/staging`, which is not delivered)
- [ ] No plan run against staging: the only non-comment change is the text of two CloudWatch alarm descriptions, which a deploy will update in place
- [ ] The README's new-environment steps have not been run in an account other than ours

## Notes for Reviewers

- The reviewer asked for README lines 90 to 101 (the trigger table and the paragraph after it) to be dropped. A short list of how a deploy starts is kept, since the README is the only place that says it.
- The new patterns match widely outside infrastructure, and each remaining delivery area fails until it is cleaned: ADR numbers in 62 files (the constitution among them), backlog numbers in about 35. Two need a decision rather than an edit: the constitution cites ADRs as the record of its exceptions, and applied migrations carry backlog numbers in comments but are never edited (Principle XIV).
