# RAG decision table

"Basis" names the entry in [sources](sources.md) a row leans on; "practice" means no listed source, so present it as a rule of thumb. Nothing here was measured on your corpus; the last column says what would settle it.

## Is retrieval the right tool?

| Option | Reach for it when | Cost, and when to skip | Basis | Evidence that decides |
|---|---|---|---|---|
| Whole corpus in the prompt, with prompt caching | The corpus fits in the context window (Anthropic's post put the line near 200,000 tokens) | Input tokens on every call, reduced by caching. Skip when the corpus changes too often for the cache to hold | Anthropic | Corpus token count; cache hit rate |
| Static RAG pipeline | Large corpus, single-lookup questions, answers must cite sources | An index and an eval set to maintain. Skip when questions need several dependent lookups | Lewis et al. | Baseline recall@k on labeled queries |
| Agentic search | Multi-step questions where the next lookup depends on the last result | Several model calls per question and variable latency. Skip when latency is tight | practice | Share of questions one pass cannot answer |
| Fine-tuning | The gap is behaviour, format or domain language, not missing facts | Training data, retraining on change, no citations. Skip when facts change or must be traceable | practice | Failures that remain with the right context in the prompt |

## Retrieval stage

| Option | Reach for it when | Cost, and when to skip | Basis | Evidence that decides |
|---|---|---|---|---|
| Lexical baseline (BM25) | Always, as the first measured baseline | A lexical index. Do not skip the measurement | BEIR | Its recall@k is the number to beat |
| Hybrid lexical plus dense, fused by rank | Queries mix exact identifiers, names or code with paraphrases | Two indexes, two searches per question. Skip when one retriever meets the recall target | Cormack et al., Anthropic | Fused recall@k against each single run |
| Cross-encoder reranking | Recall at depth is good but the top few are noisy | One model pass per candidate. Skip when the latency budget has no room | Nogueira and Cho, BEIR | nDCG@k before and after; added latency |
| Late interaction (ColBERT-style) | Reranker-like quality is needed at lower query cost | Token-level vectors make the index larger. Skip when index size is the constraint | Khattab and Zaharia | Quality and latency against a cross-encoder |

## Index-time context

| Option | Reach for it when | Cost, and when to skip | Basis | Evidence that decides |
|---|---|---|---|---|
| Contextual chunk headers (title and heading path) | Chunks use pronouns or names defined elsewhere | Almost nothing. Skip when chunks are already self-contained | practice | Recall on queries that name the document or product |
| Contextual retrieval (generated context per chunk) | Headers are not enough to situate a chunk | One model call per chunk at index time. Skip when the corpus changes too fast | Anthropic | Retrieval failure rate before and after |

## Query-time rewriting

Each adds a model call before retrieval. Adopt one only when the eval shows the failure it targets.

| Option | Reach for it when | Skip it when | Basis |
|---|---|---|---|
| HyDE (embed a hypothetical answer) | Short or vague queries far from document wording, with no labels to train on | Queries are precise, or a wrong draft would steer retrieval off topic | Gao et al. |
| Multi-query (several paraphrases, fused) | Recall is low because users word things differently | Latency is tight, or fusion already covers the gap | practice |
| Decomposition (sub-questions) | Questions combine facts from different places | Questions are single-hop | practice |

## Corpus-wide questions

A graph or community-summary index (GraphRAG-style) fits when users ask about themes across the whole corpus, which no top-k of chunks can answer. It costs model calls over the entire corpus at index time, again when the corpus changes. Basis: Edge et al.

## Controls that are not optional

Per-stage budgets and the two-layer eval are covered in the skill itself.

| Control | Rule | Why |
|---|---|---|
| Access control | Filter by the caller's permissions inside the retrieval query, before ranking | Text that reaches the prompt can reach the answer; a filter after generation cannot undo that |
| Freshness | Store a version or timestamp per chunk, propagate deletions, define the acceptable lag | A stale chunk produces a confident, cited, wrong answer |

## Figures quoted in the sources

These are the sources' own results, not predictions for another corpus.

- Anthropic reports that contextual embeddings with contextual BM25 cut the top-20-chunk retrieval failure rate by 49%, and by 67% with reranking added.
- The same post reranked 150 candidates down to 20.
- Cormack et al. fixed the fusion constant at k = 60 in a pilot and note that the choice was not critical.
