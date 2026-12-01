## Summary

Makes the foundation layer (root README and `justfile`, `engineering/docs/`) deliverable to CSG: it removes the references their reviewer cannot follow and the three items left over from his review of their pull request 3. A dry-run delivery of the layer now passes the Focus-specific check.

## Related

- Jira: SCRUM-212
- Follows #264

## Changes

### Engineering docs

- Backlog decision, question, and item numbers (`D2`, `Q-10`, `F-05`, `L-03`), epic numbers and "Owner: epic N", Jira keys and links, and `FLOW-nn` citations are gone from all the docs that had them. Where one carried meaning, the sentence now says it in words: "Empty until Q-10 is answered" is "Empty until the Commission decides the values".
- `data-model.md`: the owner column of the lookup tables and the per-table "Owner" notes are removed, with the paragraph on how epics own tables.
- `roles-and-permissions.md`: the `admin` role is "whoever runs the system for the Commission", not Focus.
- `security/false-positives.md`: the two ZAP entries and the Checkov entry no longer cite a ticket. See the note below: the register is reworded here, not brought up to date.
- ADR links are unchanged.

### README and justfile

- The two coverage badges, which point at this repository's Codecov project, are removed.
- The flows line is removed from the repository structure, and the `asdf which python` line from Getting Started.
- The `justfile` comment on `scan-iac` no longer cites a ticket.

### Delivery

- `scripts/deliver/unchecked.txt` adds the two flow documents, which stay delivered until the API layers that read them are redelivered.

## How to Test

```bash
cd engineering/api && just test-coverage   # some tests read these docs
pre-commit run --files $(git diff --name-only origin/main)
```

## Checklist

- [x] `just test-coverage`: 607 passed, 100% coverage
- [x] `pre-commit` passes (markdownlint)
- [x] `deliver.sh` builds the layer in a throwaway repository without a Focus-specific match
- [ ] Not a full plain-language pass: `platform-contract.md`, `security/infrastructure.md`, `data-model.md`, and the design docs were edited where they carried internal references, not read sentence by sentence
- [ ] The 15 CodeRabbit comments on CSG's pull request 3 are not addressed

## Notes for Reviewers

- **The coverage badges are removed for us too.** One README serves both repositories.
- **`false-positives.md` is out of date, not only reworded.** It still accepts two ZAP findings and keeps Checkov report-only, and `.zap/rules.tsv` and the `scan-iac` recipe still agree with it, although the response headers policy those entries waited for is in `headers.tf`. Removing the ignores and making Checkov fail the build is security work for its own ticket.
- **Dead links remain in the client repository** for every ADR link, until the ADRs are delivered.
