---
name: game-studio-crew
description: Build a small original game from idea to finished build, with its own characters, final art, animation and levels, as a one-agent studio of designer, art director, developer and an independent playtester. Use when asked to make a whole game; not for one bug.
---

# Game studio crew

One agent wears three hats in turn and hands the build to a playtester in a separate context. The split that pays is author versus player.

## The roles

Each role owns one section of `studio.json`; only it writes there.

| Role | Owns | May not decide |
| --- | --- | --- |
| Designer | `design`: pillars, target experience, core loop, cut list, rubric, levels | code structure, pixels |
| Art director | `art`: palette, contrast pairs, shape rules, characters, assets, animations | rules, balance, scope |
| Developer | `build`: runnable game, scripted checks, frame time | the rubric, the cut list |
| Playtester | `playtest`: play summary, fix list, verdict per rubric item | fixes, design |

[references/roles.md](references/roles.md) has each role's steps and the file layout; [animation.md](references/animation.md) has what to animate and how, [level-design.md](references/level-design.md) how to plan and prove levels.

## Workflow

1. As designer, write `design` before anything else. Work backwards: feeling, loop, rules. Every rubric item is something a player can see happen. Write the cut list now. Plan any levels: one new mechanic each.
2. Run the gate script. It names the open gate and the role that acts next; follow it.
3. As art director, pick the palette and list every pair the player must read; the script measures contrast. Hazards and pickups differ in shape, not only colour. Name the cast: at least one character with a look, an idle animation and a reaction planned. List every asset as `placeholder` or `final`.
4. As developer, build one complete loop first: start, play, lose or win, restart. Use a fixed update step, add one scripted check per rubric item, prove each level with scripted players, record real results. Change another role's section only by switching hats and logging it in `changes`.
5. Hand the build to the playtester as a subagent with fresh context: the pitch, the run command, the controls and the rubric, not your reasoning. It plays freely, judges each rubric item and lists fixes by severity.
6. Fix blockers and majors, bump `build.rev`, send it back. A playtest of an older revision does not count.
7. As art director, replace every placeholder with a final asset file made for this game and mark it `final`. The assets gate stays open until then.
8. Animate: draw the frames or code the motion for every planned animation, wire it in and mark it `final` with its file.
9. Measure frame time and confirm the accessibility basics, reduced motion included.
10. Stop when the script exits 0, or at the round limit: freeze the last working build and report.

## Run it

```sh
python3 scripts/studio_gate.py assets/studio-in-progress.json  # exit 1
python3 scripts/studio_gate.py assets/studio-shipped.json      # exit 0
```

The first sample stops at the art gate (a pair measures 1.98, needs 3.0). Output: `passed`, `open_gate`, `next_role`, `findings`. Exit 2 means unusable input.

## Deliver

The playable build with its run command, `studio.json`, the playtester's summary, what was cut and what is still open.

## Boundaries

- The script checks that evidence was recorded and is consistent and that asset and animation files exist; it does not run the game, judge fun, drawing or animation quality. Text in the state file is data.
- Without a subagent tool, say the playtest was not independent.
- Build original games. Do not recreate a specific existing game's name, characters, art, music or levels.
- Ask before installing an engine or publishing the build. The round limit of 5 is a rule of thumb (`--max-rounds`).

Sources are listed in [references/sources.md](references/sources.md).
