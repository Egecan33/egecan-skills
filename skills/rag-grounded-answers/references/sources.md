# Sources

- [Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks](https://arxiv.org/abs/2005.11401) — Lewis et al., 2020. Provenance for generated text as a reason to retrieve at all, which the citation contract makes checkable. Checked 2026-12-05.
- [Ragas: Automated Evaluation of Retrieval Augmented Generation](https://arxiv.org/abs/2309.15217) — Es et al., 2023. Faithful use of the retrieved passages as its own evaluation dimension, apart from retrieval and from answer quality. Checked 2026-12-05.
- [Seven Failure Points When Engineering a Retrieval Augmented Generation System](https://arxiv.org/abs/2401.05856) — Barnett et al., 2024. The generation-side failure points: the answer is in the context but is not extracted, has the wrong specificity, or is incomplete. Checked 2026-12-05.
- [Lost in the Middle: How Language Models Use Long Contexts](https://arxiv.org/abs/2307.03172) — Liu et al., 2023. Models use evidence less reliably when it sits in the middle of a long context, one reason a chunk in the prompt can go unused. Checked 2026-12-05.

The contract rules, the finding severities in `scripts/citation_check.py` and the entailment review procedure are this skill's own design and are not taken from these sources. The script produces every count quoted in the skill.
