---
name: write-regression-test
description: Write a test that fails for one specific defect or contract break and passes once it is fixed. Use after finding a bug or when changing behavior others depend on; not for raising a coverage percentage.
---

# Write a test that can fail

A regression test earns its place by failing when the defect comes back. Many tests added after a bug pass both before and after the fix, so they protect nothing. Start from the failure, not from the code.

## Workflow

1. State the behavior to protect and how a wrong implementation could still look right. That second part decides what to assert.
2. Read the existing test setup and follow its conventions. Do not bring in a new framework or dependency for one test.
3. Choose the lowest layer that can show the defect without mocking away the behavior under test. A unit test that stubs the broken function proves nothing about it.
4. Pin down the inputs, the expected observable outcome, the boundary cases and the error behavior. Keep setup synthetic and deterministic: fixed seed, fixed clock, no real services.
5. Write the expected value by hand or from the specification. Recomputing it with the same logic as the implementation repeats the bug in the test.
6. Check sensitivity: the test should fail on the unfixed code and pass on the fixed code. Get the unfixed code from a git worktree at the parent commit, or revert only your fix hunk and restore it. If neither is possible, break the fix on purpose and confirm the test goes red; otherwise report sensitivity as unverified.
7. Run the new test, then the tests around it. Widen to integration checks only when an interface or a side effect is at risk.

Use [the risk matrix](references/risks.md) to choose which failure modes deserve a test.

## Deliver

The mapping from behavior to check, the test code unless only a plan was asked for, the commands you ran with their results, and the gaps that remain.

## Boundaries

Do not assert incidental wording, log lines or ordering nobody promised, because those tests break on harmless changes. Do not disable or skip a failing test to make a suite pass. A request for a test plan does not authorize changing production code.
