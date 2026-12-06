---
name: verify-done
description: Use before saying a code change is done, fixed or ready, your own included. Run the project's full checks and each acceptance check now, then report what passed, failed and was not verified; not for reviewing someone else's diff or planning work.
---

# Verify before saying done

"Done" is a claim about the world, and the working tree is the only witness. An agent that reports success from memory of what it meant to do will sometimes be wrong, and the user finds out later at a worse time. This workflow replaces the memory with evidence.

## Workflow

1. Recover the acceptance criteria from the request, not from your own summary of it. Separate what has to be true from what someone reported earlier.
2. Map each criterion to something inspectable: a command, a test, a file, an output you can read.
3. Run the checks now, in the environment you have. Read the exit status and the output. A command that started is not a command that passed, and a result from before your last edit is stale. Run what CI runs, not only the tests the request names: a change that passes its own tests can break a caller elsewhere. Read the CI config, package scripts or Makefile for the command. If the full run is not feasible, run the packages your diff touches and mark the rest not run. A failure you think predates your change stays failed until you run that check on the base code too (`git stash`, run it, `git stash pop`). Without that run, report it as failed with cause not established, never as pre-existing.
4. Read the final diff or file list. Look for changes outside the request, files you meant to add and did not, leftover debugging code and anything your change orphaned.
5. Compare evidence to claims. Mark each criterion as passed, failed, not run or blocked. For blocked, name the missing prerequisite and the narrower claim the evidence does support.
6. Stop adding checks when the meaningful risks are covered. A new failure or a new change reopens the list.

Use [the evidence ledger](references/ledger.md) when there are several criteria.

## Deliver

Lead with anything failed or unverified. Then what changed and why, then the ledger: each criterion with its check, result and limitation. Keep three kinds of evidence apart, since they answer different questions: static checks (it parses, it lints), execution (it ran and produced this) and behavior (it does what the user wanted).

## Boundaries

Do not turn a limitation into a pass, and do not average one critical failure away under many trivial passes. Verification does not authorize releasing, deploying, pushing, publishing or messaging anyone.
