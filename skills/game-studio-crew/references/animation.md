# Animation

For the art director planning `art.animations` and the developer wiring them in.

## What to plan

One entry per animation: `{"subject", "state", "frames", "status", "file"}`.

- `subject`: a character from `art.characters`, or an asset name for things that are not characters (a pickup, a button, a screen).
- `state`: what the subject is doing. Every character needs `idle` and at least one reaction; the gate checks that much.
- `frames`: how many drawn frames it has, or `0` when the motion is made in code from one picture.
- `status`: `planned` until it plays in the build, then `final`.
- `file`: the frame sheet, or the module that makes the motion. The motion gate checks that it exists.

States worth planning for a small game, in the order to make them:

| State | When it plays | Why it matters |
| --- | --- | --- |
| `idle` | Whenever nothing else does | A character that never moves reads as a picture, not a character |
| a reaction to success | Pickup, save, hit landed | Tells the player the action counted |
| a reaction to harm | Hit taken, life lost | Tells the player what went wrong and where |
| `enter` and `exit` | Spawn, death, leaving the screen | Things that pop in or vanish look like bugs |
| `win` and `lose` | Result screen | The face of the result |
| a warning | Before a threat lands | Gives the player time to act |

Give the player's own character the most states, then whatever the player touches, then scenery.

## Two ways to make one

**Drawn frames.** Draw the poses as separate pictures or as one sheet and switch between them. Use this when the shape itself changes: eyes close, an arm rises, a mouth opens. Two frames are enough for a blink, a wave or a snap. Keep the baseline and the outline weight the same in every frame so the character does not jitter.

**Motion in code.** Move, turn, scale or fade one picture. Use this for bobbing, leaning into a turn, hopping, shaking, sinking and popping in.

Most characters want both: a drawn blink on top of a coded bob.

## Making it read

- **Squash and stretch.** Scale wider and shorter on landing, taller and thinner on take-off, and keep the area about the same. Even 5% is visible.
- **Anticipation.** A small move the other way before a big one: crouch before a jump, pull back before a lunge.
- **Ease.** Start and stop gradually. Straight-line motion at constant speed looks mechanical. An overshoot past the end and back makes a pop feel springy.
- **Offset.** Give every instance its own phase, from its id or position, so ten boats do not bob in step.
- **Follow-through.** Loose parts (a flame, a flag, a tail) keep moving a moment after the body stops.
- **Exaggerate at game size.** A motion that looks right at full zoom disappears at 40 pixels. Check it at the size the player sees.

Timing, as a rule of thumb to start from and then tune by eye:

| Kind | Length |
| --- | --- |
| Blink | 0.1 to 0.15 s closed, every 2 to 5 s at irregular intervals |
| Hit or pickup reaction | 0.15 to 0.4 s |
| Exit, such as sinking or bursting | 0.5 to 1 s |
| Idle loop | 1.5 to 3 s per cycle |
| Screen shake | under 0.4 s, falling off |

A reaction has to start on the frame the event happens. Length is for the tail, not for a delay at the front.

## Wiring

- Drive animation from render time, not from the fixed update step, and never let it change the simulation. The same inputs must still give the same run with every animation switched off.
- Load every frame before the first draw. Switching to a picture that is still loading shows a blank frame.
- An effect that outlives its object (a boat that sinks after the simulation removed it) is the client's own short-lived copy. Remove it when it ends.
- Freeze effects while the game is paused.

## Reduced motion

Some players get dizzy or ill from motion, and the operating system lets them say so. Read the setting (`prefers-reduced-motion` in a browser) and, when it is on:

- drop screen shake, parallax, large scaling and anything that moves across much of the screen;
- keep changes that carry information, as a swap between poses with no movement between them;
- keep the game playable and every event still visible.

Apart from that setting, do not flash a large part of the screen more than three times in a second.

Record it as `build.accessibility.reduced_motion`; the ship gate asks for it.

## Before marking one final

- It plays in the real build, at game size, in the state it was planned for.
- It starts on the event and ends back in a sensible state.
- Frame time is still within budget with the busiest scene on screen.
- With reduced motion on, the event is still visible.
