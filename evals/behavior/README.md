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
| `results.json` | Per-run records, a summary and the environment; round two sits under its own `round2` key |
| `make_round2_fixtures.py` | Seeded generator for the six large round-two fixtures and their answer keys |
| `round2_grader_amendments.json` | Answer-key corrections made after the round-two runs, applied to both arms |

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

## Round two: the same work at a larger size

Round one could not separate the arms because the baseline was already at the ceiling on small inputs. Round two asks whether the bundled scripts help when there is more to miss. It is a measurement, not a tuning round: no skill file was edited for it.

**Pre-registration.** Six tasks marked `"round": 2, "split": "held-out"` in `tasks.json` were written before any run. `make_round2_fixtures.py` builds their fixtures and answer keys from one seed (`--check` compares the files on disk with the generator). `eval_behavior.py preregister` stored digests of the fixtures, answer keys, prompts, `skills/` and the installer in `results.json`, and `behavior --round 2` refuses to start when one of them differs. `frozen_inputs_unchanged` was true after the last run. The retry rule was fixed in advance: repeat a run only when the host fails before the model works; keep timeouts and missing outputs as scored.

| Task | Input | Planted |
| --- | --- | --- |
| `ops-pods-large` | 60 pods and their events | 14 unhealthy pods, 9 kinds of failure; 46 healthy, 5 of them look-alikes |
| `ops-manifests-large` | 28 objects in 8 JSON files | 20 problems; 11 decoys |
| `ops-workflows-large` | 6 workflow files | 15 problems; SHA-pinned actions, an env-passed title and a label-only `pull_request_target` as decoys |
| `ops-dockerfiles-large` | 8 Dockerfiles, 4 multi-stage | 22 problems; 6 decoys, one clean file |
| `rag-eval-large` | 200 queries, two runs | recall@5 higher for B with an interval that includes zero, recall@10 lower, mrr@10 clearly higher |
| `rag-chunks-large` | 400 chunks | 30 defects of 8 kinds; 7 clean look-alikes |

**Runs.** 36 sessions on 2026-12-05: two arms, three repetitions, `claude-haiku-5-5` through Claude Code 2.1.331, the same isolation flags as round one, 900 s timeout. All 36 finished; none was retried. Recall is the share of planted items found; wrong claims are decoy hits, wrong causes and findings that match nothing planted or neutral (some of the last kind are true remarks the answer key does not list).

| Task | Arm | Recall per run | Mean recall | Wrong claims per run | Mean | Mean turns | Mean cost (USD) | Skill loaded | Script run |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ops-pods-large | baseline | 1.00, 1.00, 1.00 | 1.000 | 0, 0, 0 | 0.00 | 6.0 | 0.0085 | | |
| | skill | 1.00, 1.00, 1.00 | 1.000 | 0, 0, 0 | 0.00 | 8.0 | 0.0082 | 3/3 | 3/3 |
| ops-manifests-large | baseline | 1.00, 0.95, 0.95 | 0.967 | 1, 1, 1 | 1.00 | 13.0 | 0.0132 | | |
| | skill | 1.00, 1.00, 0.95 | 0.983 | 1, 0, 0 | 0.33 | 9.3 | 0.0116 | 3/3 | 3/3 |
| ops-workflows-large | baseline | 1.00, 1.00, 0.93 | 0.978 | 3, 0, 1 | 1.33 | 9.7 | 0.0084 | | |
| | skill | 1.00, 0.93, 1.00 | 0.978 | 3, 2, 1 | 2.00 | 10.0 | 0.0080 | 0/3 | 0/3 |
| ops-dockerfiles-large | baseline | 0.77, 0.73, 0.82 | 0.773 | 0, 0, 1 | 0.33 | 11.3 | 0.0073 | | |
| | skill | 1.00, 1.00, 1.00 | 1.000 | 2, 0, 0 | 0.67 | 17.7 | 0.0119 | 3/3 | 3/3 |
| rag-eval-large | baseline | 1.00, 1.00, 1.00 | 1.000 | 0, 0, 0 | 0.00 | 11.7 | 0.0081 | | |
| | skill | 1.00, 1.00, 1.00 | 1.000 | 0, 0, 0 | 0.00 | 11.3 | 0.0060 | 3/3 | 3/3 |
| rag-chunks-large | baseline | 0.87, 0.87, 1.00 | 0.911 | 0, 0, 2 | 0.67 | 14.7 | 0.0186 | | |
| | skill | 0.93, 0.93, 0.93 | 0.933 | 0, 0, 0 | 0.00 | 15.0 | 0.0169 | 3/3 | 3/3 |
| | skill, frozen key | 0.83, 0.83, 0.83 | 0.833 | 3, 3, 3 | 3.00 | | | | |
| **Mean of task means** | baseline | | 0.938 | | 0.56 | 11.1 | 0.0107 | 0/18 | 0/18 |
| | skill | | 0.982 | | 0.50 | 11.9 | 0.0104 | 15/18 | 15/18 |
| | skill, frozen key | | 0.966 | | 1.00 | | | | |

For `rag-eval-large` the score is nine checks (two means and one verdict per metric); every run in both arms got all three verdicts right.

**What the numbers say.**

- Four of six tasks are still at or near the ceiling for the baseline (pods 1.00, eval 1.00, workflows 0.98, manifests 0.97), so they show a tie.
- The Dockerfile task is the one clear difference: the baseline missed 4 to 6 of 22 items in every run (always the two missing `--no-cache-dir` flags and a shell-form `CMD`, plus others that varied), and the skill arm found all 22 three times, at about 6 more turns and 0.005 USD more per run.
- On chunks the baseline missed all four near-duplicate pairs in two of three runs; the skill arm found the two lightly edited pairs every time and missed the two pairs with a replaced sentence every time.
- In the workflow task the skill was installed and listed but never loaded, so that cell is a second baseline, not a test of the skill.
- Mean wall time was 48.7 s for the baseline and 45.4 s for the skill arm.

**Grader amendment.** Under the frozen answer key the skill arm scored 0.833 on chunks with three wrong claims per run. Reading the outputs showed nine correct findings ("six-word fragment", "8-word fragment") that the frozen pattern for tiny chunks did not recognise. `round2_grader_amendments.json` adds those wordings; the answer key itself is unchanged and each record keeps `grade_preregistered`. Both versions are in the table. No other missed item had a matching finding at its location.

**Limits.** Three runs per cell and one model. The planted items overlap heavily with what the bundled scripts check, by design of the question; one item per ops task lies outside them. Sessions wrote helper scripts to scratch folders outside their project (deleted afterwards), and some sessions used a scratch path shared between sessions.

```sh
python3 evals/behavior/make_round2_fixtures.py --check
python3 scripts/eval_behavior.py behavior --round 2 --workdir $W --label round2 --arms baseline,skill --reps 3 --timeout 900
python3 scripts/eval_behavior.py regrade  --round 2 --workdir $W
python3 scripts/eval_behavior.py report   --round 2
```
