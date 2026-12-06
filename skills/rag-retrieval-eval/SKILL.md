---
name: rag-retrieval-eval
description: Score a retrieval run against graded labels with recall, hit rate, precision, MRR and nDCG at k, bootstrap intervals and a paired comparison of two runs. Use when measuring or comparing retrievers, chunkings or rerankers; not for judging generated answers or citations.
---

# RAG retrieval evaluation

Pays off when someone says a retrieval change "looks better". It needs relevance labels per query (`qrels`) and one or two ranked runs over the same chunk ids. `--qrels` takes JSON, BEIR TSV or TREC text. `--run` takes `{"run": {"<qid>": [{"id": "c1", "score": 1.2}]}}`.

## Workflow

1. Build the query set from real queries first: search logs, support tickets. Add synthetic queries only after a person has reviewed them, because a query generated from a chunk reuses its wording and flatters every retriever.
2. Label the chunks that answer each query, graded: 2 answers it, 1 helps. Keep unanswerable queries in the set with an empty label. They are excluded from retrieval means and are what the answer-level evaluation uses to test abstaining.
3. Store each label with its document and a quoted span, not only the chunk id. Ids change when the chunking changes, and labels that cannot be re-mapped must be redone.
4. Choose k from how many chunks actually reach the prompt. If five chunks go in, recall@5 bounds what the answer can use. Deeper cutoffs only matter as reranker input.
5. Pick the metric for the question: recall@k for whether the evidence arrived, hit@k when one chunk is enough, MRR for how early the first relevant chunk appears, nDCG@k for graded ordering, precision@k for how much noise rides along.
6. Evaluate retrieval separately from generation. A retrieval score is deterministic, needs no model call and locates the loss. An end-to-end answer score mixes retrieval misses with generation errors.
7. Split the queries. Tune on a development split and report the test split once per decision. A number tuned on the test split describes the fit, not the system.
8. Compare runs with the paired bootstrap and read the interval, not only the mean. If it includes zero, the improvement is not shown. Collect more queries; trying other seeds is not evidence.
9. Read the queries that got worse with `--per-query`. A flat mean can hide a trade between query types.

## Run it

Paths are relative to this skill's folder.

```sh
python3 scripts/retrieval_metrics.py --qrels assets/qrels.json --run assets/bm25_run.json --k 1,3,5 --compare assets/fused_run.json --metric recall@3
```

Exit 0 with JSON; exit 2 means unusable input. On the bundled synthetic sample:

- `queries.scored` is 5; `q5` is listed under `no_relevant_documents`. Queries missing from the run are listed and scored as zero.
- `metrics` gives the mean and `ci95` for each metric and cutoff of `--run`.
- `compare` is the other run minus `--run`: mean difference 0.3 on recall@3, interval [0.0, 0.7], `interval_excludes_zero` false. Five queries cannot separate the two runs, and `notes` says so.

nDCG here is linear gain with a log2(rank + 1) discount; the docstring states it exactly. Tools that use exponential gain give different numbers on graded labels, so check before comparing nDCG across tools.

## Deliver

- metrics with intervals, and why these cutoffs
- the paired comparison with a plain verdict: shown, not shown, or worse
- excluded and missing queries, and the size of the query set
- the per-query regressions worth reading

## Boundaries

- Unlabeled chunks count as not relevant. A new retriever that finds good unlabeled chunks is penalised, so label its top results before concluding.
- The interval covers query sampling only. It ignores label errors and is rough below about thirty queries (a rule of thumb the script prints as a note).
- The script scores rankings, never answer text. Citation and support checks belong to the sibling skill rag-grounded-answers.
- The bundled runs are synthetic and only demonstrate the script.
- See [sources](references/sources.md).
