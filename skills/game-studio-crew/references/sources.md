# Sources

The workflow is written in this skill's own words; nothing is copied from the pages below.

- [ChatDev: Communicative Agents for Software Development](https://arxiv.org/abs/2307.07924) — Qian et al., 2023. Fixed phase order, role instructions, and caps on revision rounds; its ablation found role instructions mattered most. Checked 2026-12-05.
- [MetaGPT: Meta Programming for a Multi-Agent Collaborative Framework](https://arxiv.org/abs/2308.00352) — Hong et al., 2023. Each role hands over a named, structured document instead of chat; running the code and feeding back errors. Checked 2026-12-05.
- [GameGPT: Multi-agent Collaborative Framework for Game Development](https://arxiv.org/abs/2310.08067) — Chen et al., 2023. Classify the genre before planning; a reviewer against invented and redundant tasks. Checked 2026-12-05.
- [OpenGame: Open Agentic Coding for Games](https://arxiv.org/abs/2604.18394) — Jiang et al., 2026. One agent working through design, assets, code and verification by build, test and run. Checked 2026-12-05.
- [GUI Agents for Continual Game Generation](https://arxiv.org/abs/2605.28258) — Huang et al., 2026. A separate playtester that plays the build; removing it and letting the author self-check lowered the pass rate. Checked 2026-12-05.
- [MDA: A Formal Approach to Game Design and Game Research](https://users.cs.northwestern.edu/~hunicke/MDA.pdf) — Hunicke, LeBlanc, Zubek, 2004. Designing backwards from the player's experience to dynamics to mechanics. Checked 2026-12-05.
- [Fix Your Timestep!](https://gafferongames.com/post/fix_your_timestep/) — Glenn Fiedler, 2004. A fixed update step fed from an accumulator, separate from rendering. Checked 2026-12-05.
- [Game Loop](https://gameprogrammingpatterns.com/game-loop.html) — Robert Nystrom, Game Programming Patterns, 2014. The loop, update and state vocabulary used for the developer role. Checked 2026-12-05.
- [Window: requestAnimationFrame()](https://developer.mozilla.org/en-US/docs/Web/API/Window/requestAnimationFrame) — MDN. Driving the render loop of a browser game. Checked 2026-12-05.
- [Understanding SC 1.4.3 Contrast (Minimum)](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) and [SC 1.4.11 Non-text Contrast](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html) — W3C, WCAG 2.2, 2023. The 4.5 and 3.0 contrast ratios and the luminance formula the script uses. Checked 2026-12-05.
- [Game Accessibility Guidelines, basic tier](https://gameaccessibilityguidelines.com/basic/) — Ellis et al., since 2012. The accessibility basics checked at the ship gate. Checked 2026-12-05.
- [Measure performance with the RAIL model](https://web.dev/articles/rail) — Google web.dev. An explicit frame-time budget. Checked 2026-12-05.

The four-role split and the round limit are this skill's own choices, informed by the papers above; they are not a published result.
