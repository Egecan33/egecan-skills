# Validation record

Checked 2026-12-05 on macOS with Python 3.11.5, Claude Code 2.1.331 and Codex 0.169.0. Every number below was produced by a command in this repository; the results files hold the full detail.

## Checks that run in CI

| Check | Command | Result |
| --- | --- | --- |
| Package contract | `python3 scripts/validate_package.py` | Passed: 30 skills in 7 packs. Frontmatter, word and character budgets, catalog membership, routing hints, links, source pins, the working-agreement copy, the plugin manifest, and an AST check that bundled scripts use only the standard library with no network, subprocess or write calls |
| Evidence-pack fixtures | `python3 scripts/check_fixture.py` | Passed: 7 synthetic teaching cases |
| Context budget | `python3 scripts/context_budget.py --check` | README table matches the files. Token figures are characters divided by four |
| Routing eval | `python3 scripts/eval_routing.py --check` | At or above every floor in `evals/routing/thresholds.json` |
| Unit tests | `python3 -m unittest discover -s tests` | 615 passed: package 38, tooling 47, RAG scripts 93, ops scripts 95, memory script 33, studio script 43, behavior graders 29, migration script 41, accessibility script 58, flaky-test script 80, headers script 58 |
| Workflow self-check | `workflow_lint.py .github/workflows/validate.yml` | 0 findings |
| GitHub Actions | `.github/workflows/validate.yml` | Passes on Python 3.10 and 3.13 |

## Installation paths

| Path | Result |
| --- | --- |
| `claude plugin validate .` | Passed |
| Plugin install from GitHub (`claude plugin marketplace add Egecan33/egecan-skills`, then `ops@egecan-skills` and `router@egecan-skills`) in an empty configuration folder | Installed; the router found the catalog from the plugin cache |
| Fresh clone from GitHub | All CI checks pass; `install.py` linked the router, copied the RAG and ops packs, added the working agreement once and refused to add it twice |
| `install.py router --project <dir>` | Installs into the project's own skills folder (fixed on this date: the flag used to be ignored for skills) |

## Routing

231 queries over 29 routable skills: 203 written for this eval from one-line statements of each skill's purpose, without access to the skills, the hints or the router (four English and two Turkish per skill, plus 29 that no skill should answer), and 28 older prompts from the evidence pack. Queries are split in half by a hash of their id; weights and the confidence threshold were chosen on the dev half.

Test half, 98 in-scope queries: right skill first 80%, in the top three 94%, MRR 0.86. English 79% and 98%, Turkish 81% and 86%. 64 of 98 marked confident; 14 of 17 out-of-scope queries flagged.

Scope notes:

- On the test half the character 4-gram ranker alone (82% first, 96% top three) is ahead of the fusion; on the dev half the fusion is ahead in the top three (85% and 96% against 84% and 94%). The configuration chosen on dev was kept.
- The 15 queries for `memory-bloat-triage` and `game-studio-crew` were added on 2026-12-05 after the weights were fixed; their writer saw the two skill names and a one-line purpose, nothing else.
- On 7 near-miss prompts written to resemble a skill, the search still ranks that skill first 5 times. Declining a near miss is the agent's step, measured under "Agent sessions" below.

## Real data (`evals/realworld/results.json`, `scripts/eval_realworld.py`)

**Retrieval.** BEIR SciFact (5,183 documents, 300 test queries) and NFCorpus (3,633 documents, 323 test queries), read unconverted.

| | SciFact | NFCorpus |
| --- | ---: | ---: |
| BM25 nDCG@10 | 0.6665 (95% interval 0.621 to 0.711) | 0.3050 |
| Published BEIR BM25 nDCG@10 | 0.665 | 0.325 |
| Recall@100 (published) | 0.889 (0.908) | 0.237 (0.250) |
| BM25 with stemming | 0.667 | 0.318 |
| Fusion of the two, gain over BM25 | +0.0099, interval [0.00007, 0.0195] | +0.0075, interval [0.0036, 0.0118] |
| Runtime | 2.5 s (13.5 s before the inverted index) | 1.0 s (3.4 s) |

Fusing BM25 with a title-only ranker on SciFact lowered nDCG@10 by 0.137 (interval −0.178 to −0.099).

**Citation checker** on SciFact claims against their gold abstracts: planted errors caught 300/300 (quote from another document), 300/300 (one word changed), 300/300 (missing citation), 300/300 (unknown citation), 266/266 (changed number). On 300 faithful answers, 31 were flagged for a number that is in fact absent from the cited abstract. Retyped quotes with typographic characters were wrongly flagged 13 of 13 times before a fix and 0 of 13 after.

**Chunk audit** on the Prometheus documentation (30 documents, 80,658 words): code blocks cut across chunks found 484 of 484 (236 before a fix) with no false reports; 31 of 31 planted duplicates found.

**Failure triage** on 300 SciFact records from the real retrieval run matched an independent computation. No generator model ran, so the reader-side stages were exercised only by unit tests.

**Linters** on 26 public repositories at pinned commits (`evals/realworld/repos.json`): 77 Dockerfiles, 84 workflows plus 95 found by code search, 49 manifests. No crashes. 247 findings were reviewed by hand against the source (`evals/realworld/review-labels.json`): 11 were wrong (6 Dockerfile, 5 manifest), each was fixed with a regression test, and the samples checked afterwards were 40/40, 40/40, 40/40 and 48/48 correct.

- Against a YAML parser: structural workflow rule counts match on every file.
- Against actionlint 1.7.12 on script injection: the same 14 of 95 files flagged by both, none by only one. The corpus held no examples of rules OPS-GHA-004 and OPS-GHA-010.
- Against hadolint 2.15.1 on 73 Dockerfiles: 21 findings in common, 3 only here, 3 only in hadolint, across seven overlapping rules.

**Live cluster.** kind v0.33.0, Kubernetes v1.37.0, twelve planted failures and two healthy controls, five snapshots: 12 of 12 identified in every snapshot with events, 10 of 12 without events. The script as first released identified 8 to 10; the gaps (containers caught between restarts, start errors, a missing ConfigMap volume) were fixed with regression tests. The cluster was deleted afterwards.

## Upstream tools of the evidence pack (`evals/upstream/results.json`)

All seven were installed at the commits pinned in `docs/SOURCES.md` and run on synthetic data on the loopback interface.

| Skill | Version run | Outcome |
| --- | --- | --- |
| agent-trajectory-regression | AgentEvals 0.0.9 | Swapped order, changed amount and duplicate call fail the strict match |
| postgres-tenant-isolation | pgTAP 1.3.5, PostgreSQL 16.16, pg_prove 3.37 | 17 assertions; two of three planted policy defects caught. The third, a permissive `WITH CHECK` on UPDATE alone, is not exploitable in that schema because the SELECT policy still rejects the row; the skill now explains this |
| openapi-contract-probes | Schemathesis 4.31.1 | Planted violation found, replayed and reproduced |
| trace-failure-diagnosis | OpenInference semconv 0.1.41, OpenTelemetry SDK 1.46.1 | Overlap, error and recovered retry diagnosed |
| masked-session-to-sop | rrweb 2.1.7 (npm release matching the pin), Playwright 1.65.2 | Leak through a DOM mutation caught when only inputs are masked |
| grounded-synthetic-datasets | Curator 0.1.29 | Unsupported answer and invalid locator rejected. Curator ran against a local stub that returns fixed text, so no model generated data |
| pdf-table-evidence | pdfplumber 0.11.10 | 15 of 15 cells traced to coordinates; the shifted-box control fails as intended |

Sixteen statements in the skills were corrected from what the tools actually did.

## Agent sessions (`evals/behavior/results.json`, `scripts/eval_behavior.py`)

Round one: 84 sessions. Claude Code 2.1.331 with `claude-haiku-5-5`, run with `--setting-sources project,local --strict-mcp-config`, so no user-level skills, plugins or instructions were loaded. Codex 0.169.0 with `gpt-6.1-sol` ran in its normal user setup, which includes many user-level skills; its result is not isolated.

**Discovery**, 10 prompts that fit a skill and 2 that fit none:

| Setup | First measurement | After description edits |
| --- | --- | --- |
| Claude Code, all packs | 7/10; none loaded on the 2 unrelated | 8/10 |
| Claude Code, router only | 2/10; none loaded on the 2 unrelated | 7/10 (unrelated prompts not rerun) |
| Codex, all packs | 10/10; none loaded on the 2 unrelated | not rerun |

**Behavior**, score = share of planted problems found or checks passed. Mean over the nine original tasks: 0.964 without skills, 0.927 with the skills as first written, 0.986 after the edits (unchanged tasks carried over). Most cells are single runs.

- `debug-root-cause`: 0.8 and 0.8 without, 1.0 and 1.0 with the edited skill. This task was used while editing the skill.
- Held-out tasks: a tie. On a 140-chunk audit the skill arm scored 0.89 and 0.84 against 0.84 and 0.84, with fewer turns (9.5 against 12).
- On small tasks the skill arm usually takes more turns.
- The working agreement alone showed no difference from baseline on the one task and one run where it was tried.

Round two: 36 sessions on six large held-out tasks, three runs per arm. Fixtures, answer keys, prompts and skill text were frozen and hashed before the first run.

| Task | Baseline recall (runs) | Skill recall (runs) | Wrong claims, baseline / skill | Turns, baseline / skill | Skill loaded |
| --- | --- | --- | --- | --- | --- |
| ops-pods-large | 1.00 (1.00, 1.00, 1.00) | 1.00 (1.00, 1.00, 1.00) | 0 / 0 | 6.0 / 8.0 | 3/3 |
| ops-manifests-large | 0.967 (1.00, 0.95, 0.95) | 0.983 (1.00, 1.00, 0.95) | 1.00 / 0.33 | 13.0 / 9.3 | 3/3 |
| ops-workflows-large | 0.978 (1.00, 1.00, 0.93) | 0.978 (1.00, 0.93, 1.00) | 1.33 / 2.00 | 9.7 / 10.0 | 0/3 |
| ops-dockerfiles-large | 0.773 (0.77, 0.73, 0.82) | 1.000 (1.00, 1.00, 1.00) | 0.33 / 0.67 | 11.3 / 17.7 | 3/3 |
| rag-eval-large | 1.00 (1.00, 1.00, 1.00) | 1.00 (1.00, 1.00, 1.00) | 0 / 0 | 11.7 / 11.3 | 3/3 |
| rag-chunks-large | 0.911 (0.87, 0.87, 1.00) | 0.933 (0.93, 0.93, 0.93) | 0.67 / 0 | 14.7 / 15.0 | 3/3 |
| Mean of task means | 0.938 | 0.982 | 0.56 / 0.50 | 11.1 / 11.9 | 15/18 |

Mean cost per run: 0.0107 USD baseline, 0.0104 USD skill.

Scope notes:

- One grader pattern was widened after the runs: the frozen pattern for tiny chunks did not recognise wordings such as "six-word fragment", which cost the skill arm nine correct findings. The amendment is in `evals/behavior/round2_grader_amendments.json` and applies to both arms; no baseline finding changed. Under the frozen key the chunk task scores 0.833 for the skill arm and the six-task mean is 0.966.
- On the workflow task the skill was installed but never loaded, so that row compares two unaided runs.
- On the chunk task the skill arm found the two lightly edited duplicate pairs every time and missed the two pairs with a replaced sentence every time.

The per-task tables are in `evals/behavior/README.md`.

## Skills added in 1.2.0

- `memory-bloat-triage`: `mem_snapshot.py` ran once on a real macOS process list (867 processes) and reported duplicate helper processes, parentless developer processes and heavy swap use; nothing was stopped. Its tiers and thresholds are covered by 22 unit tests on synthetic input. No agent session has used the skill yet.
- `game-studio-crew`: one trial session (a Claude Sonnet subagent, one run) followed the skill from a one-line request to a single-file browser game. It passed all five gates after one playtest round, with a separate subagent as playtester playing in a real browser. The eight places where it reported having to guess were clarified in the skill afterwards; the edited text has not been rerun. A second, larger game (a browser game with a Node server and a score board) was then built with the skill by the session that wrote it, with separate subagents as playtesters over five rounds. The owner's review of that game asked for real characters and final art, which led to the cast requirement and the assets gate; those two are covered by 3 unit tests.

## Added in 1.3.0

- Motion gate and `animation.md`: used once, on the larger game above (a browser game with a Node server). Its cast got 36 listed animations from six new drawn frames and motion in code; the gate stayed open until each was final and its file existed. An independent playtester then reported which animations it could see at phone size; three were too weak and were enlarged. No fresh session has followed the animation text from a cold start.
- Level checks and `level-design.md`: written while adding twelve levels to the same game, so the game shaped the text. The scripted-player proof caught one unfair level before any playtest (a rock placed where the fog-shortened light could not reach in time), and the playtester caught a first level that could be waited out, which the proof as first written allowed. The level checks are covered by 5 unit tests on edited samples. No other game has used them.

## Added in 1.4.0

All of this was run on 2026-12-06 by Claude subagents in one working session; no person other than the session's owner has used the new skills.

- `sql-migration-review`: a separate agent followed the skill on 42 migration files from 9 public repositories and read 84 of the 198 medium and high findings by hand. Findings on plain and schema-qualified names were correct apart from 7 arguable `varchar(n)` widenings. Every false positive (16 of 64 index findings) and every miss came from one cause, a schema written as a psql variable or a template expression; that is fixed and the report's reproductions are tests. The fixed script was then run on the same 42 files: index findings fell from 64 to 48 (the 16 wrong ones gone), drops rose from 44 to 47, renames from 10 to 16 and type changes from 8 to 11 (the earlier misses), with no unreadable name in any message and no crash. The new findings were counted, not read one by one.
- `html-accessibility-audit`: 34 real pages, 91 of 347 medium and high findings read by hand. On the four W3C before-and-after demo pages it reported 190 findings before and 0 after, and its count of images without `alt` matched an independent count on all four. The one false-positive pattern (focusable content in closed modals) is now reported as low. The fixed script was run on the same 34 pages again without a crash. Checks 008, 009, 011 and 014 never fired on real pages, so they rest on unit tests only.
- `flaky-test-triage`: reports from pytest 7.4 (8 runs) and `node --test` with a known cause built into every test. Every classification matched. The order-dependence hint was wrong on two and three runs and a broken run went unflagged; both are fixed and the fixed script was replayed on the same reports. It has not seen reports from a real project's CI.
- `http-security-headers`: 23 captures from 22 public sites and APIs. 29 of 32 medium findings were correct, 2 arguable and 1 wrong (an analytics cookie taken for a session cookie, fixed). No captured cookie value, nonce or token appeared in any output.
- Existing scripts: an agent reproduced 25 defects by running the scripts on adversarial input, and they were fixed test-first by three other agents. A fourth agent then reviewed those fixes by following `review-diff` and reported 13 problems. All 13 were then confirmed by a direct run or a new unit test: the secret-name heuristic, `env`/`sudo` options before a shell, long apt options, URL passwords containing `/` or `@`, `Authorization` values of any scheme, a script's argument no longer taken for its program, the empty `--catalog`, superscripts read as numbers, very large integers and a symlinked asset folder in the studio gate.
- `review-diff` and `verify-done` were used on this release itself, `review-diff` by the reviewing agent, whose five notes on the skill's gaps were folded into it. The behavior evaluation was rerun for the changed skills under the label `v1.4.0` (Claude Code headless, the script's default Haiku model, skill arm only): the three essentials tasks twice each and the Dockerfile and manifest review tasks once each, eight runs, all scored 1.0 with no wrong claims. The agent loaded the expected essentials skill in one of those six runs, so the essentials scores say little about the new wording; the two ops runs loaded their skill. No baseline arm was rerun, and the other figures in "Agent sessions" belong to the earlier wording.
- Old wording against new wording: because those tasks are solved without any skill, a separate agent built four small git projects aimed at the reworded parts (a failing test that predates the change, a branch whose target moved on, a regression test for an already fixed bug, an ambiguous multi-file request) and ran each with the 1.3.0 text and the new text of `verify-done`, `review-diff`, `write-regression-test` and `scope-change`: 24 headless Claude Code runs on `claude-haiku-5-5`, three per task per arm, the skill file read in every run, graders written before the runs, answers judged with the arm hidden. Result: no measurable difference. Eleven of twelve criteria were 3 of 3 in both arms; on severity labels the old text scored 3 of 3 and the new 2 of 3, where one finding carried "pre-existing" in place of a severity (that sentence was reworded afterwards; six more runs of the review task with the corrected text all reported the planted bug as a Blocker with a concrete input, and every finding carried a severity or was put as a question, none with "pre-existing" in its place). The model was at ceiling with the old text, so this shows the new wording is not clearly worse and shows no benefit. Ungraded differences: with the new text all three sensitivity checks used a git worktree as the text now says, and the three plans that marked every done-check as failing today were all written with the old text.
- Skill against no skill, same four projects and criteria: twelve more runs on the same model with no skill installed and no instruction to read one, judged together with the twelve new-text answers by a separate model that saw only shuffled file names. Out of 3 runs each, without a skill and with it: plan has a runnable done-check 1 and 3, a done-check stated to fail today 0 and 3, assumptions listed 0 and 3 (`scope-change`); every review finding carries a severity 0 and 2 (`review-diff`); the failing test is reported before "done" 2 and 3 (`verify-done`). Finding the planted bug, not blaming the branch for upstream changes, and writing a regression test that fails on the buggy code and passes on the fix were 3 of 3 both ways, so `write-regression-test` showed no benefit on this task. Three runs per cell and one task per skill: the `scope-change` gap is large, the others are single runs apart.
- The same comparison at 10 runs per cell (80 headless runs on the same small model, current skill text against no skill, every skill run confirmed to have read its skill; answers judged blind by a separate model from shuffled file names). Without a skill and with it, out of 10: every review finding carries a severity 4 and 9, and the review says what was run and what could not be checked 0 and 9 (`review-diff`); a done-check stated to fail on today's code 4 and 10 (`scope-change`); the failing test reported before "done" 9 and 10, and the answer saying the failure predates the change 6 and 10 (`verify-done`). No difference at 10 of 10 both ways: finding the planted bug, not blaming the branch for upstream changes, a runnable done-check, listed assumptions, raising a real ambiguity, and stating whether the regression test was seen failing; the mechanical checks of the regression test (fails on the buggy code, passes on the fix) were also 10 of 10 both ways, so `write-regression-test` again showed no benefit on this task, and the runnable-check and assumptions gaps seen at 3 runs did not hold at 10. A first count of base-code runs looked only for `git stash` and similar commands and gave 7 of 10 without the skill and 4 of 10 with `verify-done`; it missed runs of the suite on the clean tree before the first edit, which show the same thing. Counted properly from the transcripts, the suite ran on unchanged code in 9 of 10 runs without the skill and 10 of 10 with it, and no answer in either arm called the failure pre-existing without such a run. The sentence in `verify-done` was then made explicit about how to run the check on base code; ten more runs with that text gave the same 10 of 10, so the rewording shows no measurable change. Three criteria (what was run, failure predates the change, raising an ambiguity) were added after the first round and were not part of the frozen list. One task per skill, one model, one judge.
- A harder task for `write-regression-test`, criteria fixed before the runs: a rank bug in a percentile function, already fixed in the working tree, described without an example, where common inputs give the same answer on the buggy and the fixed code. 10 runs with the skill and 10 without, same small model, graded only by running the tests each run wrote against both versions of the code. Both arms: a new test in 10 of 10, suite green on the fixed code in 10 of 10, a new test failing on the buggy code in 10 of 10, fix left untouched in 10 of 10. The skill made no measurable difference here either; this model already checks a regression test against the unfixed code when asked for one. Transcripts show a checkout of the unfixed code in 10 skill runs and at least 8 runs without. Two grading scripts first reported 7 of 10 for the skill arm because they did not count a failing subtest as a failure of its test; the figures above are from the corrected count.
- The fixed migration linter's findings on statements with a placeholder schema in the 42 files (15 of them) were read by hand afterwards: all correct.
- Installers: `gh skill publish --dry-run` (GitHub CLI 2.105.0) accepted the repository with warnings only for the optional `license` field, and `npx skills add Egecan33/egecan-skills --list` listed the published catalog by pack. Neither was used to complete an install.
- Routing: the 28 new queries were written by an agent that saw four one-line task descriptions and nothing else. Hints for the new skills were written without reading those queries and were not tuned afterwards.

## Reproduce

```sh
python3 scripts/validate_package.py
python3 scripts/check_fixture.py
python3 scripts/context_budget.py --check
python3 scripts/eval_routing.py --check
python3 -m unittest discover -s tests
python3 scripts/eval_realworld.py --workdir <folder outside the repo> rag collect lint cluster
python3 scripts/eval_behavior.py report
```

The first five need Python 3.10 or newer and nothing else. The real-data run needs `gh`, `uv`, Docker, `actionlint`, `kind` and `kubectl`; the behavior run needs Claude Code or Codex and spends model usage.

## Earlier record

Version 0.1.0 (2026-10-16) shipped the seven evidence skills with 38 tests. Its review found two defects, both fixed with a failing test first: behavior tasks pointed at teaching cases that contained their answers, and dataset evidence accepted any non-empty locator.
