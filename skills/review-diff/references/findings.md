# Finding guide

## A finding answers five questions

1. Which input or state triggers it?
2. What observable behavior goes wrong?
3. Why does the changed code cause it?
4. Where is it (file and line in the diff)?
5. What already in the code might prevent it, and did you check?

If you cannot answer the first two, it is a question for the author, not a finding. Ask it as a question.

## Wording

Weak: "This might cause issues with null values."

Checkable: "`parse_order()` line 88: when `items` is an empty list, `items[0]` raises `IndexError`. The old code returned `None` here and `checkout()` line 140 relies on that. No test covers an empty order."

## Severity by consequence

| Level | Meaning |
| --- | --- |
| Blocker | Data loss, security exposure, wrong results for ordinary input, or a crash on a main path |
| Major | Wrong behavior on a realistic edge case, or a contract broken for existing callers |
| Minor | Correct but fragile: missing test for changed behavior, unclear error, resource left open on a rare path |
| Note | Optional improvement. Keep these few and separate |

## Filters

- Report each defect once, at the most useful location.
- The absence of a pattern you prefer is not a correctness finding.
- A concern that depends on an unknown external requirement is a limitation of the review. Record it as one instead of inventing a blocker.
- Pre-existing problems are out of scope unless the change makes them worse. Mention them separately if they matter.
- Generated files, lock files and vendored code get a glance for surprises, not a line review.

## What to check when time is short

Changed conditionals and their boundaries, error handling that was removed or broadened, anything touching authentication or authorization, database writes and migrations, and public interfaces whose callers are outside the diff.
