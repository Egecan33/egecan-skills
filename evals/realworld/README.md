# Real-world evaluation of the bundled RAG and ops scripts

`results.json` holds measurements of the bundled scripts on public data and on
a throwaway cluster. Every number in it came from a run of
`scripts/eval_realworld.py`; nothing is estimated.

## What ran

| Stage | Input | Scripts |
| --- | --- | --- |
| `rag` | BEIR SciFact and NFCorpus (test split), `prometheus/prometheus` docs at a pinned SHA | `hybrid_search.py`, `retrieval_metrics.py`, `rag_triage.py`, `citation_check.py`, `chunk_audit.py` |
| `collect` | Dockerfiles, workflows and Kubernetes manifests from the repositories in `repos.json`, each at a pinned SHA | none (download only) |
| `lint` | the collected files | `dockerfile_lint.py`, `workflow_lint.py`, `manifest_lint.py`, compared with hadolint, actionlint and a PyYAML reading of the same workflows |
| `cluster` | a kind cluster with the workloads in `cluster/broken-workloads.json` | `pod_triage.py`, `manifest_lint.py` |

Each stage also runs the scripts as they were at the commit named in
`results.json` (`baseline`), so every change to a script has a before and
after number.

## Files

- `results.json`: all measurements, one section per stage.
- `repos.json`: the repositories, SHAs and file paths that were fetched. No
  third-party file content is stored here.
- `review-labels.json`: the verdicts from reading the source behind a seeded
  sample of findings (`correct`, `wrong`, with a note).
- `cluster/broken-workloads.json`: the planted failures. Each pod carries the
  finding id it should produce in the `realworld-eval/expect` annotation.

## Reproduce

```sh
python3 scripts/eval_realworld.py --workdir /path/outside/the/repo rag collect lint cluster
```

Stages can be run one at a time. `--workdir` must be outside the repository;
downloads and intermediate files stay there.

Needed on the machine: Python 3.10+, network access, `gh` (signed in, for the
GitHub API), `uv` (PyYAML for the YAML to JSON step), Docker with the
`hadolint/hadolint` image, `actionlint`, `kind` and `kubectl`. The bundled
scripts themselves need none of these.

The `cluster` stage creates a kind cluster named `egecan-skills-test` with its
own kubeconfig inside the work directory, passes
`--context kind-egecan-skills-test` on every `kubectl` call and deletes the
cluster when it ends, also after an error.

## Reading the numbers

- The published BM25 figures are from the BEIR paper (arXiv 2104.08663,
  Table 2). That baseline indexes title and text with a different analyzer, so
  a small gap is expected.
- `rag_triage.py` was fed real retrieval output and an oracle reader. No
  generator ran, so the reader-side stages were not exercised.
- Citation answers are built from SciFact claims and their gold abstracts.
  Planted errors are mechanical (a quote from another document, one changed
  word, a changed number, a missing or unknown citation).
- For the chunk audit, the cut tables and cut code blocks are known because
  the evaluation does the chunking itself and records where it cut. That
  gives recall and precision for RAG-CHUNK-005 and 006 only.
- Linter precision is over the reviewed sample, per rule, not over all
  findings. The sample is drawn with a fixed seed in one stream, so changing
  the corpus changes which findings are sampled; labels are keyed by file,
  rule and line and are reused when they still apply.
- The `workflow_targeted` group was found by code search for specific
  patterns, one file per repository. It is biased towards those patterns on
  purpose and should not be read as a rate for typical repositories.
- hadolint could not parse a few Dockerfiles that use heredocs; they are
  left out of the agreement figures and listed in `results.json`.
- Pod states in the cluster move between `Running`, `Error` and
  `CrashLoopBackOff`; five snapshots are taken for that reason and each is
  scored on its own.
