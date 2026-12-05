# Hypothesis record

Keep one row per explanation. The table stops you from testing the same idea twice and from confirming an idea with a check that could not have failed.

| Explanation | Evidence for | Evidence against | Check that would rule it out | Result | Decision |
| --- | --- | --- | --- | --- | --- |
| Cache returns a stale entry | Failure only after a deploy | Fails with cache disabled too | Run with cache bypassed | Still fails | Ruled out |
| Timezone conversion drops an hour | Failing rows are near midnight | none yet | Run the failing input with a fixed UTC clock | Passes | Supported |

A check that passes under every explanation tells you nothing. Pick the check whose outcome differs between them.

## Intermittent failures

- Record seed, timing, environment and how often it fails over a fixed number of runs. "Sometimes" is not a measurement.
- Compare controlled runs. Change one thing: order, concurrency, clock, network, data size.
- Suspect shared state first: test order, global caches, temporary files, ports, wall-clock time, unseeded randomness.
- A fix for a flaky failure needs more runs than the failure rate implies. If it failed one time in twenty, three green runs prove nothing.

## Instrumentation

Log only the values the current hypothesis needs. Remove the logging afterwards, or say why it stays. Never print credentials, tokens or personal data to learn something else.

## Is the regression test sensitive?

A useful regression test fails because of the original defect and passes with the fix. Confirm the first half when you can: run the test against the unfixed code in a scratch copy. Do not disturb the user's working tree to simulate the old behavior.

## When every explanation is ruled out

Go back to step one. The description of the failure is probably wrong: a different input, a different version, or a different code path than the one being read.
