## Summary

Prepares the foundation layer for delivery to CSG. Their reviewer questioned whether the flow documents belong in the public repository; two of them were delivered only because API tests read them. This moves those tests to a folder that is not delivered, so the flows no longer need to be.

## Related

- Jira: SCRUM-212

## Changes

- `engineering/api/tests/flows/test_flows_match_the_code.py`: the three tests that compare `product/context/flows/` with the code (the application transitions against FLOW-06, the event types against FLOW-07), moved from `test_application_transitions.py` and `test_events.py`. `scripts/deliver/exclude.txt` keeps the folder behind.
- `test_application_transitions.py`: one test renamed, since it no longer sits beside the flow tests.
- `scripts/deliver/unchecked.txt`, read by `deliver.sh`: files the Focus-specific check does not read. It lists the constitution, which is delivered as it stands.
- `scripts/deliver/focus-specific.txt`: the ADR patterns are removed. ADR links stay in delivered files while delivering the ADRs is discussed with CSG.

## How to Test

```bash
cd engineering/api && just lint && just test-coverage
```

## Checklist

- [x] `just lint` passes (ruff, format, pyright)
- [x] `just test-coverage`: 607 passed, 100% line and branch coverage
- [x] The same with `--ignore=tests/flows`, as the client will run it: 604 passed, 100%
- [x] `pre-commit` passes

## Notes for Reviewers

- The flows cannot leave the client repository in the same push as this. The client's copies of the two test files still read them, and those copies change only when the API layers are redelivered, which waits on those layers being cleaned for the delivery check.
- With the ADR patterns gone, ADR links in delivered docs are dead links in the client repository until the ADRs are delivered.
