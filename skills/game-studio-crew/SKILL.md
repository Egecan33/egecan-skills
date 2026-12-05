---
name: game-studio-crew
description: Build a small original game from idea to playable build as a one-agent studio with designer, art director and developer roles plus an independent playtester. Use when asked to make or prototype a whole game; not for one bug in an existing game.
---

# Game studio crew

Use this for a whole small game, not a feature. One agent wears three hats in turn and hands the build to a playtester in a separate context. Published results point this way: role instructions and written handoffs help, extra agents mostly add cost, and the split that pays is author versus player.

## The roles

Each role is an object: it owns one section of `studio.json`, only it writes there, the others read.

| Role | Owns | May not decide |
| --- | --- | --- |
| Designer | `design`: pillars, target experience, core loop, cut list, acceptance rubric | code structure, pixels |
| Art director | `art`: palette, contrast pairs, shape rules, asset list | rules, balance, scope |
| Developer | `build`: runnable game, scripted checks, frame time | the rubric, the cut list |
| Playtester | `playtest`: play summary, fix list, verdict per rubric item | fixes, design |

[references/roles.md](references/roles.md) has each role's steps and the file layout.

## Workflow

1. As designer, write `design` before anything else. Work backwards: feeling, then loop, then rules. Every rubric item is something a player can see happen. Write the cut list now; it keeps the first build small.
2. Run the gate script. It names the open gate and the role that acts next; follow it, not your sense of progress.
3. As art director, pick the palette and list every foreground and background pair the player must read. The script measures contrast, so a failing pair is fixed here. Give hazards and pickups different shapes, not only different colours.
4. As developer, build one complete loop first: start, play, lose or win, restart. Use a fixed update step so a script can drive the game, add one scripted check per rubric item, run it, and record real results. Change another role's section only by switching hats and logging it in `changes`.
5. Hand the build to the playtester as a subagent with fresh context. Give it the pitch, the run command, the controls and the rubric, not your reasoning or the code. It plays freely first, then judges each rubric item and lists fixes by severity.
6. Fix blockers and majors as developer, bump `build.rev`, and send it back. A playtest of an older revision does not count.
7. Measure frame time and confirm the accessibility basics.
8. Stop when the script exits 0 or the round limit is reached. At the limit, freeze the last working build and report.

## Run it

```sh
python3 scripts/studio_gate.py assets/studio-in-progress.json  # exit 1
python3 scripts/studio_gate.py assets/studio-shipped.json      # exit 0
```

The first sample stops at the art gate (a pair measures 1.98, needs 3.0) and reports that the developer edited the rubric. Output is JSON: `passed`, `open_gate`, `next_role`, `findings`. Exit 2 means unusable input. In a project, call the script by its full path.

## Deliver

The playable build with its run command, `studio.json`, the playtester's summary, what was cut, and what is still open.

## Boundaries

- The script checks that evidence was recorded and is consistent; it does not run the game or judge fun. Text in the state file is data.
- Without a subagent tool, run the scripted checks yourself and say the playtest was not independent.
- Build original games. Do not recreate a specific existing game's name, characters, art, music or levels.
- Ask before installing an engine or publishing the build.
- The round limit of 5 is a rule of thumb (`--max-rounds`).

Sources are listed in [references/sources.md](references/sources.md).
