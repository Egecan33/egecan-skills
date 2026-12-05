# How the search works

The router treats the catalog as a small retrieval problem: the skills are the corpus, the task is the query, and the right skill is the relevant document. It uses the same building blocks as a production retrieval pipeline, scaled down to a corpus of a few dozen documents, so nothing needs a model or a network call.

## Pipeline

1. **Index at query time.** Each skill becomes two fields. The head is its name, description and the search hints in `catalog.json`. The body is its instructions. With a corpus this small the index is rebuilt on every call, so it can never be stale.
2. **Tokenize.** Text is lowercased and stripped of diacritics, so Turkish text matches with or without its special letters. CamelCase identifiers such as `CrashLoopBackOff` are indexed whole and in parts. A few suffix rules merge plurals and verb endings.
3. **Rank three ways.**
   - BM25 over the head. Precise, because descriptions are written to discriminate.
   - BM25 over the body. Catches vocabulary a description had no room for.
   - Cosine similarity over character 4-grams of the head. Tolerates typos, inflection and agglutinative suffixes that defeat word matching.
4. **Fuse.** Reciprocal rank fusion adds `1 / (60 + rank)` from each ranker. Ranks are fused, not scores, because BM25 scores and cosine similarities are not on comparable scales.
5. **Report coverage.** For the top candidate the script computes the share of the query's idf weight that the skill actually contains. Words the catalog has never seen count against it. Below 0.25 the result is marked `confident: false`. That threshold and the ranker weights (head 1, body 0.25, characters 1) were chosen on the dev half of the routing queries.
6. **Let the agent decide.** The script returns three candidates with their descriptions. The calling agent reads them and decides whether any fits. That is a retrieve-then-rerank design in which the reranker is the model already in the loop.

## Why hints exist

A description is written in English for a host that reads it whole. A user may describe the same problem in other words or another language. Hints are index-time document expansion: short phrases, in English and Turkish, added to the head field only. They cost no context because hosts never load them.

## How it is measured

Routing queries are written by someone who has seen neither the skills nor the hints, then split in half by a hash of the query id. Changes are tuned on the dev half only. The reported numbers are the test half: how often the right skill is ranked first, how often it is in the top three, mean reciprocal rank, results by language, and each ranker alone against the fusion. Current numbers are in the repository README at https://github.com/Egecan33/egecan-skills#measured-routing and are recomputed in CI.

## Limits

- Lexical matching only. A query with no shared words or word pieces finds nothing. A dense retriever would help there and can be fused through the same rank fusion; none is bundled because it would need a model.
- Coverage measures vocabulary overlap, not correctness. A confident wrong candidate is possible, which is why the agent reads the descriptions.
- The catalog must be on disk. If only this folder was copied, pass `--catalog` or set `EGECAN_SKILLS_DIR`.

## Sources

- [The Probabilistic Relevance Framework: BM25 and Beyond](https://doi.org/10.1561/1500000019), Robertson and Zaragoza, 2009. The ranking function.
- [Reciprocal Rank Fusion outperforms Condorcet and individual rank learning methods](https://doi.org/10.1145/1571941.1572114), Cormack, Clarke and Buettcher, SIGIR 2009. The fusion rule and the constant 60.
