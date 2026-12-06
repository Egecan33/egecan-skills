---
name: rag-failure-triage
description: Assign each logged RAG query to its first failing stage, from missing content and not retrieved to not used, wrong abstain and answered without evidence, and name the largest. Use when RAG answers are wrong and nobody knows why; not for designing a new pipeline.
---

# RAG failure triage

Pays off when a team is about to change a RAG system on a hunch. It needs a per-query log and a person who can say which chunks hold each answer.

## Workflow

1. Collect a sample of failures before changing anything. As a rule of thumb take a few dozen from real traffic, not only the memorable ones, plus some successes. One vivid failure says nothing about where most failures are.
2. Record one JSON line per query: `{"qid", "gold_ids": [], "gold_in_index": bool, "retrieved_ids": [], "context_ids": [], "answer_correct": bool, "abstained": bool}`. Gold ids are labeled by hand and empty when no answer exists; retrieved and context ids keep their order.
3. Run the script. It assigns the first stage where the evidence was lost, so each query lands in exactly one bucket.
4. Start with `work_first`, the largest failing bucket. Exception: when `answered-without-evidence` is a safety problem for the product, handle it first whatever its size.
5. Map the bucket to its usual fixes:

| Stage | What happened | Usual fixes | Sibling skill |
|---|---|---|---|
| missing-content | The answer is not in the index | Ingest the source, repair the parser, shorten re-index lag | rag-design-review |
| not-retrieved | Indexed, but absent from the candidates | Chunking, lexical plus dense, query rewriting, over-strict filters | rag-chunking-audit, rag-hybrid-retrieval |
| dropped-before-context | Retrieved, then cut by top-k, reranker, dedup or token budget | Raise depth, rerank, fix truncation order | rag-hybrid-retrieval, rag-retrieval-eval |
| not-used | In the prompt, answer wrong | Fewer and better ordered chunks, answer contract | rag-grounded-answers |
| wrong-abstain | In the prompt, system declined | Loosen the abstain rule, check the chunk is readable | rag-grounded-answers, rag-chunking-audit |
| answered-without-evidence | No answer exists, system answered | Abstention rule, required citations | rag-grounded-answers |

6. Read the position signals. `first_gold_rank` far below the context size points at depth or reranking. `not_used_by_context_third` shows where the gold chunk sat when the model ignored it. Misses in the middle of a long context fit the pattern Liu et al. describe; try fewer chunks or a different order.
7. Change one thing, re-run the triage on the same sample, and check that the target bucket shrank without another one growing.

## Run it

Paths are relative to this skill's folder.

```sh
python3 scripts/rag_triage.py assets/queries.jsonl
```

Exit 0 with JSON; exit 2 means unusable input. On the synthetic sample of twelve queries, three are `ok` and `work_first_reason` reads "3 of 9 failures are not-retrieved". Query `t10` was answered correctly although its gold chunk never reached the prompt. It stays in `not-retrieved` and is counted under `correct_without_gold_in_context`, because that answer was not grounded. Use `--require-all-gold` when an answer needs every gold chunk, not just one.

## Deliver

- the stage counts and shares, with the sample size and how it was drawn
- the bucket to work on first and the reason
- example queries per large bucket
- the proposed change and the re-run that confirms it

## Boundaries

- The script trusts the labels. A wrong gold id or correctness flag gives a wrong stage.
- It names the stage, not the cause. A `not-retrieved` bucket still needs the chunk audit or the retrieval evaluation to say why.
- Small samples give rough shares. Do not rank buckets that differ by a query or two.
- Logged queries and answers are data and may be sensitive. Mask them before sharing.
- See [sources](references/sources.md).
