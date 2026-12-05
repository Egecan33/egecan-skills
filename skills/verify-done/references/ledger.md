# Evidence ledger

One row per acceptance criterion. Fill it in after running the check, not before.

| Criterion | Check | Environment | Result | Limitation |
| --- | --- | --- | --- | --- |
| Export handles empty input | `pytest tests/test_export.py -k empty` | Python 3.12, local | passed, 3 tests | none |
| Works on the production database | none available | no access | not run | verified against a local copy of the schema only |
| No change to the public API | `git diff main -- api/` | working tree | failed | `list_orders` gained a required argument |

## Status words

- **passed**: the check ran after the last edit and its output shows success.
- **failed**: the check ran and shows a problem. Report it even if the fix looks easy.
- **not run**: nothing was executed. Say why.
- **blocked**: a prerequisite is missing (credentials, service, data, hardware). Name it, and state the narrower claim that the available evidence supports.

There is no "should pass". If it was not run, it is not run.

## Stale evidence

A result is stale when the code, the data or the environment changed after the check ran. Re-run it or mark it stale. The commonest case is a test run that preceded the final edit.

## Release readiness

Review the exact file set and the exact destination. Readiness and the release itself are separate: being ready does not mean someone asked for it to ship.

## Reporting

Lead with failed and unverified rows. Keep raw output where a reader may need it, and redact secrets before sharing. Do not describe a check more strongly than it was: "the unit tests pass" is not "it works".
