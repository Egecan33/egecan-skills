# Sources

- [Contextual retrieval in AI systems](https://www.anthropic.com/research/contextual-retrieval) — Anthropic, 2024. The problem of chunks that lose their document context, and prepending a short chunk-specific context before embedding and before building the BM25 index. Checked 2026-12-05.
- [Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models](https://arxiv.org/abs/2409.04701) — Guenther et al., 2024. Separately embedded chunks lose surrounding context; late chunking embeds the long text first and pools per chunk afterwards. Checked 2026-12-05.
- [Seven Failure Points When Engineering a Retrieval Augmented Generation System](https://arxiv.org/abs/2401.05856) — Barnett et al., 2024. Chunk size and strategy as something a RAG system has to calibrate, and the missed-ranking failure that poor chunks feed. Checked 2026-12-05.
- [BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models](https://arxiv.org/abs/2104.08663) — Thakur et al., 2021. Retrieval quality as something measured on labeled queries, which is the only test a chunking change has to pass. Checked 2026-12-05.

The individual checks in `scripts/chunk_audit.py` (thresholds, the lower-case start heuristic, the shingle size) are rules of thumb of this skill, not results from these sources. Structure-aware splitting and parent-child indexing are described here as common practice without a listed source.
