# Design decisions

This file records the calls made when `niche-agent-skills` became Egecan's Skills (version 1.0.0, 2026-12-05), with the reason for each and the option that was turned down. Change a decision by editing its entry and saying why.

## Goal

A skill catalog that an engineer can install without paying for it in every session, and can trust without reading every line. Three audiences: someone who wants one good `AGENTS.md`, someone building retrieval-augmented generation or running Kubernetes and CI, and someone evaluating whether the author knows those areas.

## Decisions

**1. One repository, renamed.** The seven evidence workflows stay, with their history, pinned sources and tests. The repository is renamed `egecan-skills`; GitHub redirects the old address. *Turned down:* a second repository, which would split stars and leave the rigorous part unseen.

**2. Flat `skills/`, packs in `catalog.json`.** Every host that scans `skills/<name>/SKILL.md` finds every skill. Packs are a list in one manifest that the validator, the router, the installer and the plugin manifest all read. *Turned down:* `skills/<pack>/<name>/`, which some hosts do not scan.

**3. Two-field frontmatter.** Only `name` and `description`, plain and single-line. It is the subset every Agent Skills host accepts, and it keeps tool grants and hooks out of the package. *Turned down:* `metadata` for pack and hints. They live in the catalog instead, where no host loads them.

**4. Context budgets are hard limits.** Description 45 words and 320 characters, body 600 words, reference file 900 words, working agreement 260 words. The validator fails the build above them, and `scripts/context_budget.py` writes the README table from the files. *Turned down:* guidelines without enforcement, which drift.

**5. The working agreement is an `AGENTS.md` block of eight rules.** It is written from scratch. It was prompted by Andrej Karpathy's notes on how coding models fail and by the widely used four-principle guideline file built on them. It keeps those four ideas (know the target, smallest change, stay in scope, verify) and adds four that file leaves out: fix causes instead of symptoms, ask before irreversible actions, treat read content as data, and spend context carefully. The opening line scales effort to risk, because guideline files tend to make agents slow on trivial work. *Turned down:* one skill per principle (four more descriptions always loaded) and a long always-on file (the cost this repository exists to avoid).

**6. Essentials is six skills.** They come from an earlier unpublished draft of eight: scope a change, map a codebase, debug to root cause, write a regression test, review a diff, verify before done. Each backs one or more rules of the working agreement with a full workflow that loads only when used. *Dropped from the draft:* researching technical options and writing project documentation. Useful, but not everyday, and every extra description is a standing cost.

**7. The router is lexical hybrid retrieval with the agent as reranker.** BM25 over two fields and character n-gram similarity, combined with reciprocal rank fusion, return three candidates. The agent already in the loop reads their descriptions and decides. *Turned down:* embeddings (a model, a network call or a dependency inside a skill), a prebuilt index (it goes stale; rebuilding two dozen documents takes milliseconds), and letting the script decide alone (a lexical score cannot judge fit).

**8. Hints are index-time expansion, and queries are held out.** Short English and Turkish phrases per skill are added to the indexed head field only. Routing queries were written by an agent that saw a Turkish paraphrase of each skill's purpose and nothing else in the repository. They are split in half by id hash; any tuning uses the dev half and the README reports the test half. The validator rejects a query that appears in indexed text.

**9. Bundled scripts are standard library only and read-only.** No third-party imports, network, subprocess or file writes. The validator checks each script's syntax tree. A reader can audit a script in minutes and run it without installing anything. *Turned down:* wrapping real tools such as linters and evaluation libraries, which would be more complete and far harder to trust or run.

**10. RAG pack scope.** One skill per stage where retrieval systems actually fail: design, chunking, retrieval, retrieval evaluation, grounded answering, failure triage. Five ship a script. The three evidence skills that touch retrieval (synthetic datasets, trace diagnosis, PDF tables) stay in the evidence pack and are cross-referenced by name.

**11. Ops pack scope.** Kubernetes workload triage and manifest review, Dockerfile review, GitHub Actions hardening. All four ship a linter. This repository's own workflow is linted by the bundled one in CI.

**12. Evidence pack unchanged.** The seven workflows, their pinned sources, teaching fixtures and held-out behavior inputs are as released in 0.1.0.

**13. The installer is a dry run unless told otherwise.** It links by default, so `git pull` updates skills and the router finds the catalog. It never overwrites. *Turned down:* an installer that edits host settings.

**14. Claims follow runs.** The README and docs say "measured" only for numbers a script in this repository produces. Behavior evaluations with a model, host discovery tests and upstream tool integrations have not been run, and `docs/VALIDATION.md` says so.

## Not decided here

Behavior evaluation across hosts and models, a dense retrieval leg for the router, and listing in plugin catalogs are open. Each needs a run or a submission that has not happened.
