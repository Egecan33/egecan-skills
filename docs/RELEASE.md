# Release scope

**1.4.0 (2026-12-06).** Four skills added, the existing scripts hardened, and the everyday skills sharpened.

- New in the ops pack: `sql-migration-review` with `migration_lint.py` (17 checks for PostgreSQL migrations: long locks, rewrites, constraint scans, misplaced `CONCURRENTLY`, drops and renames) and `flaky-test-triage` with `flaky_report.py` (classifies tests across several JUnit XML reports and names the kind of flakiness the evidence fits).
- New web pack: `html-accessibility-audit` with `a11y_lint.py` (17 markup checks tied to WCAG 2.2 criteria) and `http-security-headers` with `headers_lint.py` (HSTS, Content-Security-Policy, cookie flags, CORS and disclosure headers from a saved capture).
- Each new script was then run on real input by a separate agent, and what it found was fixed with regression tests: 42 migrations from 9 public repositories, 34 HTML pages including the W3C before-and-after demo, pytest and Node reports with known ground truth, and header captures from 22 public sites.
- A bug hunt on the existing scripts reproduced 25 defects (tracebacks on unusable input, findings lost behind a UTF-8 byte order mark, secret values echoed, false positives and misses). They are fixed with regression tests, and a review of those fixes with this catalog's own `review-diff` skill found 13 more problems, most of which are fixed too; the rest are listed in the validation record.
- The six essentials skills and `skill-router` were reworded after a first-reader review: sharper "not for" clauses, the severity scale and merge-base command in `review-diff`, a rule for pre-existing failures in `verify-done`, test-first order in `debug-root-cause`.
- The repository installs unchanged with `npx skills add` and `gh skill install`, and a weekly workflow checks that every source link still answers.
- 613 unit tests.

**1.3.0 (2026-12-06).** The game studio skill now covers animation and level design.

- `game-studio-crew`: a seventh gate, motion. The art gate asks for an idle animation and a reaction for every character, and the motion gate stays open until every planned animation is final and its file is in the project. The ship gate also asks that the system's reduced-motion setting is honoured.
- New reference `animation.md`: which states to plan, drawn frames or motion in code, timing, wiring and reduced motion.
- Levels, when a game has them: each level names what it teaches and adds at most one new mechanic; every level is proved by a scripted idle player that loses and a scripted skilled player that wins, with effort rising from the first level to the last; the playtester plays the first and the last.
- New reference `level-design.md`: one new thing at a time, difference from rules instead of numbers, the difficulty curve, fairness rules as tests, picking seeds, proving levels with scripted players.
- 313 unit tests.

**1.2.0 (2026-12-05).** Two skills added, and the game studio skill now ends with final art.

- `memory-bloat-triage` (ops pack) with `mem_snapshot.py`: ranks workstation memory from saved `ps` snapshots, compares snapshots for growth, and sorts stoppable processes into auto, ask and never.
- `game-studio-crew` (new studio pack) with `studio_gate.py`: one agent as designer, art director and developer with an independent playtester, a shared `studio.json` and six gates. The art gate asks for a named cast, and the assets gate stays open until every asset is final and its file is in the project.
- 305 unit tests; 203 routing queries over 25 routable skills.

**1.1.0 (2026-12-05).** The skills and their scripts were run on real systems and corrected from the results. [The validation record](VALIDATION.md) has every number.

- Retrieval scripts read BEIR files directly and match the published BM25 baseline on SciFact; `hybrid_search.py` uses an inverted index and `retrieval_metrics.py` accepts JSON, BEIR TSV and TREC qrels.
- The linters ran on 77 Dockerfiles, 179 workflows and 49 manifests from 26 public repositories. 247 findings were reviewed by hand and the 11 wrong ones fixed, each with a regression test.
- `pod_triage.py` identifies 12 of 12 planted failures on a live kind cluster (8 to 10 in 1.0.0): containers caught between restarts, start errors and a missing ConfigMap volume are now recognised.
- `chunk_audit.py` finds code blocks cut across chunks; `citation_check.py` accepts retyped quotes with typographic characters.
- All seven upstream tools of the evidence pack were installed at their pinned commits and run; sixteen statements in those skills were corrected.
- Agent evaluation: 120 headless sessions over discovery, small tasks and six large held-out tasks (`scripts/eval_behavior.py`, `evals/behavior/`). Skill descriptions were rewritten from the discovery results.
- `install.py --project <dir>` installs skills into the project's own skills folder.
- 260 unit tests (210 in 1.0.0).

**1.0.0 (2026-12-05).** The repository is renamed from `Egecan33/niche-agent-skills` to `Egecan33/egecan-skills`. GitHub redirects the old address.

Added in this release:

- The eight-rule working agreement (`essentials/AGENTS.md`) and the essentials pack of six skills, adapted from the earlier unpublished general-purpose draft.
- The RAG pack: six skills, five with a dependency-free script.
- The ops pack: four skills for Kubernetes, Dockerfiles and GitHub Actions, each with a dependency-free linter.
- The skill router, its held-out routing evaluation, the context budget table, a dry-run installer, a Claude Code marketplace manifest and CI.

Unchanged: the seven evidence workflows from 0.1.0, with their pinned sources, teaching fixtures and held-out behavior inputs.

Original material is MIT licensed under the public handle Egecan33. Upstream license notices remain separately attributed; no upstream implementation is shipped. Copied or adapted material would need an exact-file review and a provenance entry first.

The release needs no hooks, external credentials, customer data or dependency installation. [The validation record](VALIDATION.md) states what was run and its scope.
