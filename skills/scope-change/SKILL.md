---
name: scope-change
description: Turn a change request into a runnable definition of done, stated assumptions and the smallest plan that meets it. Use before a multi-file or ambiguous change in an existing codebase; not for one-line edits or greenfield system design.
---

# Scope a change before writing it

Most wasted agent work comes from building the wrong thing well. Spend a few minutes here when a request touches several files, could be read two ways, or changes behavior other code depends on. Skip it for a typo or a one-line fix.

## Workflow

1. Read the repository's own instructions and the code path the request touches. Look at the working tree first, so someone's uncommitted work is not mistaken for the baseline.
2. Write the definition of done as checks that can fail: a test that should pass, a command with its expected output, a before-and-after example. "Works correctly" is not a check. At least one done-check must fail on the current code: a check that already passes cannot tell the change from no change.
3. List the assumptions you are making. For each one ask whether a different answer would change what gets built. If it would and the code does not settle it, ask one specific question. If it would not, write the assumption down and move on.
4. Follow the behavior to its owner (the function or module that decides it) and its consumers. Pick the smallest coherent change. Mention an alternative only when it changes the tradeoff, and say what it costs.
5. Order the steps so each one ends in a check: the step, then how you will know it worked.
6. Note anything that cannot be undone (a data migration, deleted files, a public interface change) and how to roll it back.

Use [the change worksheet](references/worksheet.md) when several files or contracts are involved.

## Deliver

A plan short enough to read in a minute: the done-checks, the assumptions, the affected files, ordered steps with their checks, and any open question that blocks correct work. If the user asked for the change itself and nothing blocks, continue into the work. Do not invent an approval gate.

## Boundaries

Keep refactors, new dependencies and cleanups out unless the request needs them. If the task turns out to be a new subsystem, say so and revise the plan before fixing an interface others will depend on. A plan does not authorize deploying, publishing or destructive steps.
