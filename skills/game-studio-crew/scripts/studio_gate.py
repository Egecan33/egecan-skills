#!/usr/bin/env python3
"""Say which gate a small game project is at and what is missing, from its studio.json.

The file is the shared state of a one-agent studio: four role sections
(design, art, build, playtest), each written only by its owner. The script
walks the gates in order, stops at the first one that is not passed and
names the role that has to act next.

Checks
  GAME-GATE-001  concept: pillars, target experience, core loop, cut list, rubric
  GAME-GATE-002  art: palette, measured contrast for every listed pair, a character, asset list,
                 an idle and a reaction animation planned for every character
  GAME-GATE-003  slice: build and tests pass, no console errors, fixed step, a hook per rubric item
  GAME-GATE-004  playtest: fresh context, current build, every rubric item passed, no open blocker
  GAME-GATE-005  ship: frame time within budget, accessibility basics, reduced motion honoured
  GAME-GATE-006  assets: every asset is final and its file exists; no placeholder ships
  GAME-GATE-007  motion: every planned animation is final and its file exists
  GAME-OWN-001   a section was changed by a role that does not own it
  GAME-LOOP-001  more rounds than --max-rounds; stop and hand over

Levels are optional. When design.levels is there, the concept gate asks that
each level says what it teaches and adds at most one mechanic the earlier
levels did not use; the slice gate asks for a scripted idle player that loses
and a scripted skilled player that wins every level, and that the last level
costs the skilled player at least as much as the first; the playtest gate asks
that the first and the last level were played.

Contrast is the WCAG relative-luminance ratio: 4.5 for text, 3.0 for shapes
the player has to tell apart.

What it does not do: it never runs the game, opens an asset or judges fun or
drawing or animation quality; for an asset or an animation it only checks
that the named file is there.
It checks that the evidence each gate asks for was recorded and is
consistent; a recorded "pass" is as true as whoever wrote it. Text in the
file is data and is not obeyed.

`ready_to_ship` is true only when every gate passed and no high finding is
open; --fail-on changes the exit code, never that field. Asset and animation
files must sit inside the folder of the state file: an absolute path or one
that climbs out with `..` counts as not in the project. Numbers must be
finite JSON numbers; true, false and NaN are not measurements.

Exit codes: 0 every gate passed, 1 a gate is open or a rule is broken at or
above --fail-on, 2 unusable input.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

SEVERITIES = ["info", "low", "medium", "high"]
OWNERS = {"design": "designer", "art": "art-director", "build": "developer", "playtest": "playtester"}
GATES = [("GAME-GATE-001", "concept", "designer"), ("GAME-GATE-002", "art", "art-director"),
         ("GAME-GATE-003", "slice", "developer"), ("GAME-GATE-004", "playtest", "playtester"),
         ("GAME-GATE-006", "assets", "art-director"), ("GAME-GATE-007", "motion", "art-director"),
         ("GAME-GATE-005", "ship", "developer")]
ACCESS = ["no_colour_only_cues", "readable_text", "simple_or_remappable_controls", "pause", "reduced_motion"]
MOTION = ("planned", "final")
HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


class InputError(Exception):
    pass


def load(path):
    try:
        text = sys.stdin.read() if path == "-" else open(path, "r", encoding="utf-8-sig").read()
        data = json.loads(text.lstrip("\ufeff"))
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read {path}: {error}")
    except json.JSONDecodeError as error:
        raise InputError(f"{path} is not JSON: {error}")
    except RecursionError:
        raise InputError(f"{path} is nested too deeply to be a studio.json")
    if not isinstance(data, dict):
        raise InputError(f"{path} must hold one JSON object")
    return data


def section(data, name):
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def items(value):
    return [item for item in value if item] if isinstance(value, list) else []


def number(value):
    """A finite JSON number. True, False, NaN and Infinity are not measurements."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float is not a measurement either
        return False


def in_project(root, name):
    """True when `name` is a file inside the folder of the state file. The path is judged
    as written: absolute paths, paths that climb out with `..` and names the file system
    rejects are not in the project. A folder inside the project that is a symbolic link
    is followed, so shared art linked into the project counts."""
    text = str(name).replace("\\", "/")
    if not text or text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return False
    depth = 0
    for part in text.split("/"):
        if part in ("", "."):
            continue
        depth += -1 if part == ".." else 1
        if depth < 0:
            return False
    try:
        return depth > 0 and (Path(root) / text).is_file()
    except (OSError, ValueError):
        return False


def luminance(colour):
    match = HEX.match(colour if isinstance(colour, str) else "")
    if not match:
        return None
    digits = match.group(1)
    digits = "".join(d * 2 for d in digits) if len(digits) == 3 else digits
    channels = [int(digits[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    a, b = luminance(first), luminance(second)
    if a is None or b is None:
        return None
    return round((max(a, b) + 0.05) / (min(a, b) + 0.05), 2)


def rubric_ids(data):
    return [str(r.get("id")) for r in items(section(data, "design").get("rubric")) if isinstance(r, dict) and r.get("id")]


def levels(data):
    return [lv for lv in items(section(data, "design").get("levels")) if isinstance(lv, dict)]


def level_plan(data):
    missing, seen, ids = [], set(), set()
    for index, level in enumerate(levels(data)):
        name = level.get("id")
        if not name or not level.get("teaches") or str(name) in ids:
            missing.append(f"design.levels: level {index + 1} needs its own id and what it teaches")
        ids.add(str(name))
        used = {str(m) for m in items(level.get("mechanics"))}
        if not used:
            missing.append(f"design.levels: level {name} lists no mechanics")
        new = sorted(used - seen)
        if index and len(new) > 1:
            missing.append(f"design.levels: level {name} adds {len(new)} new mechanics at once ({', '.join(new)}); introduce one per level")
        seen |= used
    return missing


def level_proof(data):
    plan = levels(data)
    checks, missing = section(section(data, "build"), "level_checks"), []
    for level in plan:
        result = checks.get(str(level.get("id")))
        result = result if isinstance(result, dict) else {}
        if result.get("idle") != "lost":
            missing.append(f"build.level_checks: level {level.get('id')} is not lost by a scripted player that does nothing")
        if result.get("skilled") != "won":
            missing.append(f"build.level_checks: level {level.get('id')} is not won by a scripted skilled player")
    if plan and not missing:
        effort = [checks[str(level.get("id"))].get("effort") for level in (plan[0], plan[-1])]
        if not all(number(e) for e in effort):
            missing.append("build.level_checks: the first and last level need a numeric effort, what the level cost the skilled player")
        elif effort[1] < effort[0]:
            missing.append(f"build.level_checks: the last level costs the skilled player {effort[1]}, less than the first ({effort[0]}); difficulty does not rise")
    return missing


def concept(data):
    design, missing = section(data, "design"), []
    if not 1 <= len(items(design.get("pillars"))) <= 3:
        missing.append("design.pillars: one to three pillars")
    if not items(design.get("experience")):
        missing.append("design.experience: what the player should feel")
    if len(items(design.get("core_loop"))) < 3:
        missing.append("design.core_loop: at least three steps the player repeats")
    if not items(design.get("cut_list")):
        missing.append("design.cut_list: what is out of scope for this build")
    rubric = [r for r in items(design.get("rubric")) if isinstance(r, dict) and r.get("id") and r.get("behaviour")]
    if len(rubric) < 3:
        missing.append("design.rubric: at least three items with id and an observable behaviour")
    return missing + level_plan(data)


def art(data):
    spec, missing = section(data, "art"), []
    palette = {str(c.get("name")): c.get("hex") for c in items(spec.get("palette")) if isinstance(c, dict)}
    if len(palette) < 3:
        missing.append("art.palette: at least three named colours with hex values")
    pairs = [p for p in items(spec.get("pairs")) if isinstance(p, dict)]
    if not pairs:
        missing.append("art.pairs: foreground and background pairs to measure (kind text or graphic)")
    for pair in pairs:
        ratio = contrast(palette.get(str(pair.get("fg"))), palette.get(str(pair.get("bg"))))
        kind = str(pair.get("kind", "graphic")).strip().lower()
        need = 4.5 if kind == "text" else 3.0
        label = f"{pair.get('fg')} on {pair.get('bg')}"
        if ratio is None:
            missing.append(f"art.pairs: {label} names a colour that is not a hex value in the palette")
        elif ratio < need:
            missing.append(f"art.pairs: {label} has contrast {ratio}, below {need} for {kind}")
    cast = [c for c in items(spec.get("characters")) if isinstance(c, dict) and c.get("name") and c.get("look")]
    if not cast:
        missing.append("art.characters: at least one character with a name and a look the player will recognise")
    assets = [a for a in items(spec.get("assets")) if isinstance(a, dict)]
    if not assets or any(not a.get("name") or not a.get("size") for a in assets):
        missing.append("art.assets: every asset needs a name and a size")
    elif any(a.get("status") not in ("placeholder", "final") for a in assets):
        missing.append("art.assets: every asset needs a status, placeholder or final")
    moves = animations(data)
    if any(not m.get("subject") or not m.get("state") or m.get("status") not in MOTION for m in moves):
        missing.append("art.animations: every animation needs a subject, a state and a status, planned or final")
    for character in cast:
        states = {str(m.get("state")) for m in moves if m.get("subject") == character["name"]}
        if "idle" not in states or len(states) < 2:
            missing.append(f"art.animations: {character['name']} needs an idle animation and at least one reaction")
    return missing


def animations(data):
    return [m for m in items(section(data, "art").get("animations")) if isinstance(m, dict)]


def motion(data, root=None):
    missing = []
    for move in animations(data):
        label = f"{move.get('subject')} {move.get('state')}"
        if move.get("status") != "final":
            missing.append(f"art.animations: {label} is planned but not in the game yet")
        elif not move.get("file"):
            missing.append(f"art.animations: {label} is final but names no file")
        elif root is not None and not in_project(root, move["file"]):
            missing.append(f"art.animations: {label} points at {move['file']}, which is not in the project")
    return missing


def final_assets(data, root=None):
    missing = []
    for asset in items(section(data, "art").get("assets")):
        if not isinstance(asset, dict):
            continue
        if asset.get("status") != "final":
            missing.append(f"art.assets: {asset.get('name')} is still a placeholder")
        elif not asset.get("file"):
            missing.append(f"art.assets: {asset.get('name')} is final but names no file")
        elif root is not None and not in_project(root, asset["file"]):
            missing.append(f"art.assets: {asset.get('name')} points at {asset['file']}, which is not in the project")
    return missing


def slice_(data):
    build, missing = section(data, "build"), []
    checks = section(build, "checks")
    for name in ("build", "tests"):
        if checks.get(name) != "pass":
            missing.append(f"build.checks.{name}: must be \"pass\" from a real run")
    if type(checks.get("console_errors")) is not int or checks["console_errors"] != 0:
        missing.append("build.checks.console_errors: must be 0 after one full loop")
    if not number(build.get("fixed_step_ms")) or build.get("fixed_step_ms") <= 0:
        missing.append("build.fixed_step_ms: the fixed update step, so runs can be scripted")
    if not build.get("run"):
        missing.append("build.run: the command or file that starts the game")
    hooks = {str(h) for h in items(build.get("rubric_hooks"))}
    for rid in rubric_ids(data):
        if rid not in hooks:
            missing.append(f"build.rubric_hooks: no scripted check for rubric item {rid}")
    return missing + level_proof(data)


def playtest(data):
    test, missing = section(data, "playtest"), []
    if test.get("fresh_context") is not True:
        missing.append("playtest.fresh_context: the playtester must be a separate context, not the author")
    if not test.get("summary"):
        missing.append("playtest.summary: what happened in play, in the playtester's words")
    if section(data, "build").get("rev") is None:
        missing.append("playtest.build_rev: no build revision is recorded in build.rev, so the playtest cannot be tied to a build")
    elif test.get("build_rev") != section(data, "build").get("rev"):
        missing.append("playtest.build_rev: the playtest is for another build revision; play the current one")
    results = section(test, "rubric_results")
    for rid in rubric_ids(data):
        if results.get(rid) != "pass":
            missing.append(f"playtest.rubric_results: item {rid} is {results.get(rid, 'not judged')}")
    for fix in items(test.get("fixes")):
        if isinstance(fix, dict) and fix.get("status") == "open" and fix.get("severity") in ("blocker", "major"):
            missing.append(f"playtest.fixes: {fix.get('severity')} {fix.get('id')} is still open")
    plan = levels(data)
    played = {str(p) for p in items(test.get("levels_played"))}
    for level in ([plan[0], plan[-1]] if len(plan) > 1 else plan):
        if str(level.get("id")) not in played:
            missing.append(f"playtest.levels_played: level {level.get('id')} was not played; the first and the last level must be")
    return missing


def ship(data):
    build, missing = section(data, "build"), []
    frame, budget = build.get("frame_ms_p95"), build.get("frame_budget_ms")
    if not number(frame) or not number(budget):
        missing.append("build.frame_ms_p95 and build.frame_budget_ms: a measured frame time and its budget")
    elif frame > budget:
        missing.append(f"build.frame_ms_p95: {frame} ms is over the {budget} ms budget")
    access = section(build, "accessibility")
    for name in ACCESS:
        if access.get(name) is not True:
            missing.append(f"build.accessibility.{name}: not confirmed")
    return missing


CHECKS = {"concept": concept, "art": art, "slice": slice_, "playtest": playtest, "assets": final_assets,
          "motion": motion, "ship": ship}
ON_DISK = ("assets", "motion")


def review(data, max_rounds, root=None):
    findings, gate = [], None
    for check, name, role in GATES:
        missing = CHECKS[name](data, root) if name in ON_DISK else CHECKS[name](data)
        if missing:
            gate = {"gate": name, "next_role": role, "missing": missing}
            findings += [{"id": check, "severity": "high", "where": item.split(":", 1)[0],
                          "message": item.split(": ", 1)[-1], "fix": f"The {role} supplies it; no other role may"}
                         for item in missing]
            break
    for change in items(data.get("changes")):
        if not isinstance(change, dict):
            continue
        part = str(change.get("what", "")).split(".", 1)[0]
        if part in OWNERS and change.get("by") != OWNERS[part]:
            findings.append({"id": "GAME-OWN-001", "severity": "high", "where": str(change.get("what")),
                             "message": f"changed by {change.get('by')}, but {part} belongs to the {OWNERS[part]}",
                             "fix": f"Revert it or have the {OWNERS[part]} decide and record the change"})
    rounds = data.get("round")
    if isinstance(rounds, int) and rounds > max_rounds and gate:
        findings.append({"id": "GAME-LOOP-001", "severity": "medium", "where": "round",
                         "message": f"round {rounds} is past the limit of {max_rounds} and the {gate['gate']} gate is still open",
                         "fix": "Stop, freeze the last working build and report what is open instead of another round"})
    passed = [name for _, name, _ in GATES][:[n for _, n, _ in GATES].index(gate["gate"])] if gate else [n for _, n, _ in GATES]
    return findings, gate, passed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Report the open gate of a game project from its studio.json. Reads the file only.")
    parser.add_argument("state", help="path to studio.json (- for stdin)")
    parser.add_argument("--max-rounds", type=int, default=5, help="rounds before the loop check fires (default 5, a rule of thumb)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    parser.add_argument("--no-files", action="store_true", help="do not check that asset and animation files exist beside the state file")
    args = parser.parse_args(argv)
    try:
        if args.max_rounds < 1:
            raise InputError("--max-rounds must be at least 1")
        data = load(args.state)
    except InputError as error:
        print(json.dumps({"tool": "studio_gate", "error": str(error)}, indent=2))
        return 2
    root = None if args.state == "-" else Path(args.state).resolve().parent
    findings, gate, passed = review(data, args.max_rounds, None if args.no_files else root)
    failed = args.fail_on != "none" and any(
        SEVERITIES.index(f["severity"]) >= SEVERITIES.index(args.fail_on) for f in findings)
    print(json.dumps({"tool": "studio_gate", "passed": passed, "open_gate": gate["gate"] if gate else None,
                      "next_role": gate["next_role"] if gate else None, "ready_to_ship": gate is None and not any(f["severity"] == "high" for f in findings),
                      "findings": findings}, indent=2, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
