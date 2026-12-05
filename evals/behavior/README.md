# Behavior evaluation

The only evaluation in this repository that calls a model. It asks two questions of a live agent session:

1. **Discovery.** With the skills installed in a project, does the agent load the right skill for a task that does not name it, and none for an unrelated task?
2. **Behavior.** Does the agent do the task better with the skill pack than the same agent without it?

`results.json` holds every number that was measured, with model ids, date, run counts, the isolation that applied and the skill edits made along the way. Nothing here runs in CI; `tests/test_behavior_eval.py` tests the graders offline.

## Layout

| Path | What it is |
| --- | --- |
| `tasks.json` | Behavior tasks: prompt, fixture, oracle, grader, dev or held-out split |
| `discovery.json` | Twelve short prompts, two of them unrelated to any skill |
| `fixtures/` | What is copied into the agent's project. Written for this evaluation; not the samples under `skills/*/assets` |
| `oracles/` | Planted problems and hidden tests. Never copied into the project |
| `graders.py` | Pure grading functions: no model, no network, no subprocess |
| `results.json` | Per-run records, a summary and the environment |

## How a trial runs

`scripts/eval_behavior.py` copies a fixture into a fresh folder, installs one pack with `scripts/install.py pack <pack> --project <dir> --apply --copy` for the `skill` arm (nothing for `baseline`, the working agreement alone for `agreement`), starts a headless session there and grades what it leaves behind. Review tasks ask for a JSON file of findings, scored as recall over planted problems; `wrong_claims` counts findings on items planted to be correct plus findings that match nothing in the oracle. The two repository tasks are graded by running tests: the fixture's own tests, hidden tests aimed at the cause, and the agent's tests against the original code.

Claude Code runs with `--setting-sources project,local --strict-mcp-config`, which keeps user-level skills, plugins, hooks, MCP servers and CLAUDE.md out of both arms. The host's built-in skills remain in both. Codex has no equivalent switch for user-level skills, so its numbers come from a contaminated setup; `results.json` says so.

## Reproduce

```sh
W=/tmp/behavior-eval   # projects and raw transcripts; keep it out of the repository
python3 scripts/eval_behavior.py behavior  --workdir $W --label before --reps 1
python3 scripts/eval_behavior.py discovery --workdir $W --label before --mode native
python3 scripts/eval_behavior.py discovery --workdir $W --label before --mode router --tool-limit 10
python3 scripts/eval_behavior.py discovery --workdir $W --label before --mode native --host codex --model gpt-6.1-sol
python3 scripts/eval_behavior.py regrade   --workdir $W   # grade saved transcripts again, no model
python3 scripts/eval_behavior.py report                    # rebuild the summary
python3 -m unittest tests.test_behavior_eval               # offline
```

`--tasks`, `--arms`, `--reps`, `--first-rep` and `--prompts` narrow a run. Each run is one model session, so count them before starting. Runs overwrite the record with the same label, task, arm and repetition.

## Reading the numbers

- One model per host and one or two runs per cell. A difference of one run is an observation, not a result.
- The first nine tasks turned out to be at or near the ceiling without any skill, so they cannot show a skill helping. Two harder tasks marked `added: v2` were written after that and before any v2 run.
- `dev` tasks were read while skill text was being edited. `held-out` tasks were never used to change a skill; two tasks planned as held-out were moved to dev once their transcripts had been read.
- A hit in discovery means the skill was loaded. It says nothing about whether loading it helped.
