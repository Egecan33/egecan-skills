# Sources

- [Cumulated gain-based evaluation of IR techniques](https://doi.org/10.1145/582415.582418) — Jarvelin and Kekalainen, ACM Transactions on Information Systems, 2002. Graded relevance and discounted cumulated gain, normalised by the ideal ranking. The publisher page refuses automated requests; the DOI record was confirmed through Crossref. Checked 2026-12-05.
- [trec_eval m_ndcg_cut.c](https://raw.githubusercontent.com/usnistgov/trec_eval/master/m_ndcg_cut.c) — NIST, source file. The exact variant the script implements: gain equal to the label value, divided by log2(rank + 1). Checked 2026-12-05.
- [BEIR: A Heterogenous Benchmark for Zero-shot Evaluation of Information Retrieval Models](https://arxiv.org/abs/2104.08663) — Thakur et al., 2021. Evaluating retrievers on labeled queries across varied domains, with BM25 as the baseline to include. Checked 2026-12-05.
- [Ragas: Automated Evaluation of Retrieval Augmented Generation](https://arxiv.org/abs/2309.15217) — Es et al., 2023. Retrieval quality, faithful use of the context and answer quality as separate dimensions of a RAG evaluation. Checked 2026-12-05.
- [Seven Failure Points When Engineering a Retrieval Augmented Generation System](https://arxiv.org/abs/2401.05856) — Barnett et al., 2024. Retrieval-side failure points (missed ranking, not in context) that need their own measurement apart from the answer. Checked 2026-12-05.

The percentile bootstrap over queries and the paired comparison are standard resampling, implemented in `scripts/retrieval_metrics.py` without a listed source. The thirty-query note and the advice on choosing k are rules of thumb.
