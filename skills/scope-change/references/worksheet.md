# Change worksheet

Fill in one line each. Leave a line blank only if it truly does not apply.

| Item | Answer |
| --- | --- |
| Trigger | What input or event starts the behavior |
| Before | What happens today, with a concrete example |
| After | What should happen, with the same example |
| Owner | The function, module or service that decides this behavior |
| Consumers | Callers, tests, jobs and documents that depend on it |
| Contract touched | Signature, schema, file format, CLI flag or message that changes |
| Data and configuration | Migrations, defaults, feature flags, environment variables |
| Done-checks | The checks that tell a correct change from a plausible wrong one |
| Adjacent failure | The nearest thing that could break, and how you will check it |
| Rollback | How to return to the previous behavior |

## Reading the worksheet

- If Before and After cannot be written as examples, the request is not understood yet. Ask.
- If Consumers is long, the change is not small. Consider a compatible path first: add the new behavior, move the callers, then remove the old one.
- If the only done-check is "the code compiles" or "the existing tests pass", add one check that fails today.
- If Rollback is "restore from backup", treat the change as irreversible and get an explicit yes before running it.

## During the work

Change one coherent behavior at a time. Preserve edits already in the working tree. Follow local conventions even where you would choose differently. When a required check cannot run, name the missing prerequisite instead of reporting a pass.
