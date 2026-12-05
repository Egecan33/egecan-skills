---
name: debug-root-cause
description: Use when a test fails, a bug is reported or behavior is flaky, even if the cause looks obvious. Reproduce it, test competing hypotheses, fix the cause where it lives and pin it with a regression test. Not for a failure whose fix is proven.
---

# Debug from evidence

The expensive debugging mistake is fixing the first plausible cause. The symptom goes away, the cause stays, and the next failure is harder to read. This workflow keeps the fix tied to something you observed.

## Workflow

1. Write down expected behavior, actual behavior, the failing input and the environment. Check local changes so an unrelated edit is not blamed.
2. Reproduce it with the smallest input you can. If you cannot reproduce it, say what is missing and keep every conclusion conditional.
3. Find the first point where state stops matching the contract. Work across the boundaries the failure passes through (input parsing, the call that fails, what it depends on) with targeted observations, not a wall of logging.
4. Write at least two explanations. For each, name an observation that would rule it out. Run the cheapest check that separates them, and change one variable at a time.
5. Fix the cause the evidence supports, with the smallest change, in the function that first produces the wrong value and not where it surfaced. Add a regression test aimed at that function. A test that was already failing covers one symptom; other callers of the same code stay unprotected.
6. Run the original failing case again, then the nearest behavior that could have been disturbed. Report failed checks as well as passes.

Use [the hypothesis record](references/hypotheses.md) for intermittent failures or when the first two explanations are both ruled out.

## Deliver

The cause with its evidence, the fix or the next discriminating experiment, and the checks you ran with their results. If the cause is not proven, say what is known, what is suspected and what would settle it.

## Boundaries

Do not reach green by deleting an assertion, catching and ignoring an error, loosening a comparison or retrying until a run passes. A correlation is a lead, not a cause. Keep secrets out of diagnostic output, remove temporary instrumentation when you finish, and leave production systems alone unless the user said otherwise.
