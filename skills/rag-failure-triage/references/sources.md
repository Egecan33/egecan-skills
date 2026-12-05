# Sources

- [Seven Failure Points When Engineering a Retrieval Augmented Generation System](https://arxiv.org/abs/2401.05856) — Barnett et al., 2024. The first four failure points (missing content, missed the top ranked documents, not in context, not extracted), which the stages missing-content, not-retrieved, dropped-before-context and not-used follow. Checked 2026-12-05.
- [Lost in the Middle: How Language Models Use Long Contexts](https://arxiv.org/abs/2307.03172) — Liu et al., 2023. Performance drops when the relevant information sits in the middle of a long context, which is why the script reports the third of the context that held the gold chunk. Checked 2026-12-05.
- [Ragas: Automated Evaluation of Retrieval Augmented Generation](https://arxiv.org/abs/2309.15217) — Es et al., 2023. Treating retrieval and faithful generation as separate dimensions, the same separation the stages make per query. Checked 2026-12-05.

The stages wrong-abstain and answered-without-evidence, the order of the checks and the "largest bucket first" rule are this skill's own design. The sample-size advice is a rule of thumb.
