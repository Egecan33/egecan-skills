# Validation record

Checked 2026-12-05 on macOS with Python 3.11.5 and Claude Code 2.1.331. Everything in the first table was run locally from the repository root. The second table lists what was not run.

## What ran

| Check | Command | Result |
| --- | --- | --- |
| Package contract | `python3 scripts/validate_package.py` | Passed: 24 skills in 5 packs. Covers frontmatter, word and character budgets, catalog membership, routing hints, links that stay inside a skill folder, source pins, the working-agreement copy, the plugin manifest, and an AST check that bundled scripts import only the standard library and make no network, subprocess or write calls |
| Evidence-pack fixtures | `python3 scripts/check_fixture.py` | Passed: 7 synthetic teaching cases, offline invariants only |
| Context budget | `python3 scripts/context_budget.py --check` | README table matches the files. Token figures are characters divided by four, not a tokenizer count |
| Routing eval | `python3 scripts/eval_routing.py --check` | At or above every floor in `evals/routing/thresholds.json`; README table current |
| Unit tests | `python3 -m unittest discover -s tests` | 210 passed: package 38, tooling 43, RAG scripts 69, ops scripts 60 |
| Bundled scripts on their sample data | part of the unit tests | Every script in the RAG and ops packs runs against its `assets/` files; the "bad" samples exit 1 and the "good" samples exit 0 |
| Workflow self-check | `python3 skills/github-actions-hardening/scripts/workflow_lint.py .github/workflows/validate.yml` | 0 findings |
| Plugin manifest | `claude plugin validate .` | Passed |
| Plugin install from a local checkout | `claude plugin marketplace add <checkout>`, then `claude plugin install router@egecan-skills` and `rag@egecan-skills`, in an empty configuration folder | Both installed. `route.py` run from the plugin cache found the catalog and returned `k8s-workload-triage` first for a CrashLoopBackOff query |
| Plugin install from GitHub | `claude plugin marketplace add Egecan33/egecan-skills`, then `claude plugin install ops@egecan-skills` and `router@egecan-skills`, in an empty configuration folder, against commit 36b4c04 | Both installed; `route.py` from the plugin cache returned `dockerfile-review` first for a Dockerfile query |
| GitHub Actions | `.github/workflows/validate.yml` on commit 36b4c04 | Passed on Python 3.10 and 3.13 |

## Routing numbers

188 queries over 23 routable skills: 160 written for this eval (four English and two Turkish per skill, plus 22 that no skill should answer) and 28 older prompts from the evidence pack. The 160 were written from one-line statements of each skill's purpose, without access to the skills, the hints or the router. Queries are split in half by a hash of their id. Weights and the confidence threshold were chosen on the dev half; the test half was looked at once and nothing was tuned afterwards.

Test half, 80 in-scope queries: the right skill was first for 79%, in the top three for 92%, MRR 0.85. English 76% and 98%, Turkish 83% and 83%. 52 of 80 were marked confident. 11 of 12 out-of-scope queries were flagged as not confident.

Two results that do not flatter the design, kept on purpose:

- On the test half the character 4-gram ranker alone (84% first, 96% top three) beat the fused ranking. On the dev half the fusion was ahead (85% and 96% against 83% and 92%). The sample is too small to call either one better, so the configuration chosen on dev was kept.
- On 7 near-miss prompts written to resemble a skill without needing it, that skill was still ranked first 5 times. The script returns candidates; the agent has to read the descriptions and decline. That step was not measured.

`python3 scripts/eval_routing.py --json` prints every measurement and `--misses` lists the test queries that fell outside the top three.

## What did not run

| Not run | What that leaves unknown |
| --- | --- |
| Any evaluation with a model | Whether an agent follows these skills better than it works without them, and whether the working agreement changes behavior. No such claim is made |
| Host discovery and trigger tests | Whether Claude Code or Codex picks the right skill from its description in a live session. The 28 trigger prompts and 7 behavior tasks in `evals/` are prepared, not executed |
| `npx skills add` and other third-party installers | Documented as untested |
| The ops scripts against a real cluster, registry or image build | They were run on the sample JSON, Dockerfiles and workflows in `assets/` only |
| The RAG scripts against a real corpus or retriever | Sample data only. The metric code is unit-tested against hand-computed values |
| Upstream tools of the evidence pack | No SQL, HTTP fuzzing, trace instrumentation, replay or PDF extraction was executed |

## Reproduce

```sh
python3 scripts/validate_package.py
python3 scripts/check_fixture.py
python3 scripts/context_budget.py --check
python3 scripts/eval_routing.py --check
python3 -m unittest discover -s tests
```

Python 3.10 or newer, no packages to install.

## Earlier record

Version 0.1.0 (2026-10-16) shipped the seven evidence skills with 38 tests and 33 fixture expectations. Its review found two defects, both fixed with a failing test first: behavior tasks pointed at teaching cases that contained their answers, and dataset evidence accepted any non-empty locator. Evaluator-side answers and locator checks date from that fix.
