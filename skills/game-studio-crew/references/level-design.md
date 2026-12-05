# Level design

For the designer planning `design.levels` and the developer proving them. A game with one endless loop skips this page; the gate checks levels only when `design.levels` is there.

## What to write down

`design.levels`, in play order, one entry per level:

- `id`: a short name or number.
- `teaches`: the one thing the player should be better at when the level ends.
- `mechanics`: every mechanic the level uses, by name. The gate compares the lists: a level may add at most one mechanic the earlier levels did not use.

`build.level_checks`, by level id, from real scripted runs:

- `idle`: `lost` or `won`, the result for a player that does nothing.
- `skilled`: `won` or `lost`, the result for a scripted player that plays well with a human reaction delay.
- `effort`: a number for what the level cost that skilled player: lives lost, time over par, retries. The last level must cost at least as much as the first.

`playtest.levels_played`: the level ids the playtester played. The first and the last must be among them.

## One new thing at a time

A level is a lesson with one subject. Introduce a mechanic alone, in a place where failing costs little, before it is combined with anything. Combine it with an old mechanic only after it has had a level of its own. With two new things at once the player cannot tell which one beat them.

Inside a level, or across a run of four levels, use four beats: show the idea safely, develop it under pressure, turn it (a twist that makes the player use it differently), then let the player show they have it.

## Difference comes from rules, not numbers

Players notice a new rule, a new threat, a new look. They do not notice 10% more speed. For each level ask what the player does differently here; "the same but faster" is not a new level yet.

- List each mechanic's parameters (how many, how fast, how far, how often) and change one of them at a time between neighbouring levels, so a spike can be traced to its cause.
- Give each group of levels its own look and sound, tied to its rule: fog looks like fog.
- Keep plain "more of it" for the final levels, which combine what was taught.

## The curve

Challenge above skill is anxiety; below it, boredom. Skill grows with play, so challenge has to rise, though not in a straight line.

- The first level is winnable by someone who has only read the how-to. It still has to be lost by doing nothing.
- After each level that introduces something, the next one can ease off.
- Put the hardest level last, or one before last with a victory lap after it.
- Short levels early; length is difficulty too.

## Fair

A loss the player could not have prevented teaches them to stop playing. For every mechanic, write the fairness rule and turn it into a test:

- every hazard can be seen, or is announced, at least one reaction time before it has to be answered;
- every hazard can be answered from where the player can be at that moment;
- nothing needed to answer it is hidden by another mechanic (a fog that hides the rock the player must react to is a trap);
- the first seconds of a level are safe.

Run the tests over every level; rules added later break levels made earlier.

## Fixed or generated

A hand-placed level can be tuned; a generated one is cheap but may be unfair. A workable middle for a small game: generate from a seed, then pick the seed. Run the scripted players over a few hundred seeds per level and keep one that meets the level's target, so every level is fixed and known.

## Proving a level

Script three players and run them on every level:

- **idle**: does nothing. It must lose, or the level asks nothing.
- **lazy**: repeats one motion. It must lose on every level after the first few, or there is a way through without looking.
- **skilled**: plays the right way but sees the game a human reaction time late (about 300 ms). It must win. Run it faster and slower too.

Record what each level cost the skilled player as `effort` and read it in level order. It should rise overall, with dips after introductions.

Scripted players measure difficulty, not fun. The playtester plays the first levels as a new player would, in order and through the real menu, then jumps to the last ones. Ask them which levels felt the same.

## Around the levels

- A level select that shows progress, what is open, and which level is next.
- A result screen that offers the next level first and a retry second.
- Progress saved where the player will find it again, and tested across a reload.
- At the start of a level, its name and its one new thing in a sentence.

