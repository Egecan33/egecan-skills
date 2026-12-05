# Roles and the state file

One file, `studio.json`, at the project root. Each top-level section has one owner. Switch hats explicitly ("as art director: …") so the log shows who decided what.

## Designer

Owns `design`.

- `pillars`: one to three. A feature that serves no pillar goes on the cut list.
- `experience`: what the player should feel. Decide this first and derive the loop from it.
- `core_loop`: at least three steps the player repeats.
- `cut_list`: what this build will not have. Add to it whenever scope pressure appears.
- `rubric`: at least three items, each `{"id", "behaviour"}`, where the behaviour can be observed in play ("touching a reed ends the run and shows the score"), not judged ("feels good").

- `levels`: optional, `{"id", "teaches", "mechanics"}` in play order; see [level-design.md](level-design.md).

Before handing over, pick the nearest genre and note what it always needs (a fail state, a restart, a score or goal).

## Art director

Owns `art`.

- `palette`: named colours with hex values. Three is the minimum; six is usually enough.
- `pairs`: every combination the player has to read, `{"fg", "bg", "kind"}` with kind `text` or `graphic`. The gate needs 4.5 for text and 3.0 for shapes.
- `rules`: shape language. Hazards, pickups and the player differ in silhouette, so colour is never the only cue.
- `characters`: the cast, at least one, each `{"name", "role", "look"}`. The look is a silhouette and two or three features a player recognises at game size, plus the expressions the game needs (idle, happy, hurt).
- `assets`: `{"name", "size", "status", "file"}` for each sprite, tile, icon and screen, and one entry per sound with its length as the size. Status is `placeholder` or `final`. Simple shapes are a fine first pass.
- `animations`: `{"subject", "state", "frames", "status", "file"}`, status `planned` or `final`. Every character needs `idle` and at least one reaction. [animation.md](animation.md) says which states to plan and how to make them.

Before ship, every asset is `final` and `file` names a file in the project, relative to `studio.json`. Final means made for this game in the palette and shape rules above: drawn as SVG or a sprite sheet, or produced with an image tool when one is available. Draw the cast first, then what the player touches, then scenery, then icons, so one hand shows in all of them. A coloured rectangle, a font glyph standing in for an icon, and stock art from another game are placeholders. Sound made in code counts when its `file` names the module that makes it. An animation is `final` once it plays in the build; its `file` is the frame sheet or the module that moves it.

## Developer

Owns `build`.

- `rev`: bump on every change that reaches the playtester.
- `run`: the file or command that starts the game.
- `fixed_step_ms`: the fixed update step. Advance the simulation in fixed steps from an accumulator and draw as often as the display allows, so the same inputs always give the same run.
- `checks`: `build`, `tests` (`pass` or `fail`) and `console_errors` after one full loop (start, play, end, restart), from a real run.
- `rubric_hooks`: the rubric ids that have a scripted check. Expose enough state (score, player position, game phase) for a script to assert them.
- `frame_ms_p95`, `frame_budget_ms`: the 95th percentile of the time one frame's update and draw take, over a normal run, and its budget. 16.7 ms is the budget for 60 frames per second. Say in a note what was measured and where.
- `accessibility`: `no_colour_only_cues`, `readable_text`, `simple_or_remappable_controls` (a handful of keys with an alternative set, or rebinding), `pause`, `reduced_motion` (the system setting is honoured).

Build order: one complete loop, then feedback on every action (movement, hit, pickup, end), then content. Then polish what exists.

Before the playtest, script two lazy players and run them: one that never touches the controls and one that repeats a single motion. If either does about as well as a careful player, the game has no skill in it; hand that to the designer as a balance problem and keep the scripted players as a test.

## Playtester

Owns `playtest`. Runs in a separate context and gets the pitch, the run command, the controls and the rubric. It does not get the developer's notes or the source, and it plays freely before it judges.

- `fresh_context`: true only when it really was separate.
- `build_rev`: the revision it played.
- `summary`: what happened, including where it was confused.
- `rubric_results`: `pass` or `fail` per rubric id, judged after free play.
- `fixes`: `{"id", "severity", "status", "note"}` with severity `blocker`, `major` or `minor` and status `open`, `fixed` or `wontfix`.

A playtester that drives the real build finds rendering, input and timing problems that rereading code does not. An agent playtester cannot react in real time, so it may never see the late game. Give it a recorded skilled run (inputs replayed through the real controls) and let it judge the late rubric items from that.

## Changes and rounds

- `changes`: `{"what": "design.cut_list", "by": "designer"}` for any edit after the section was first written. An entry whose `by` is not the owner is reported.
- `round`: add one each time the build goes back to the playtester. Past the limit, the script tells you to stop.

Extra keys, such as notes, are allowed in every section.
