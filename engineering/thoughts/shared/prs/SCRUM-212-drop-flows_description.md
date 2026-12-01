## Summary

The two flow documents are no longer delivered to CSG, so they never reach its `main`: nothing from the delivery stack has merged there yet. Also removes the one epic reference the last pass missed in `data-model.md`.

## Related

- Jira: SCRUM-212
- Follows #264 and #265

## Changes

- `scripts/deliver/unchecked.txt`: the two flow documents are removed. They leave the foundation path list, which is kept outside the repository.
- `engineering/docs/data-model.md`: "reserved for epic 8" is "not built yet".

## Checklist

- [x] `pre-commit` passes
- [x] No code changed

## Notes for Reviewers

The copies of `test_application_transitions.py` and `test_events.py` on CSG's open API pull requests still read the flows. Three tests there fail when run, until those layers are rebuilt from `main`, which must happen before they merge. No check on the stack runs the API tests today.
