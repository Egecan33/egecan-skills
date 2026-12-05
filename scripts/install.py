#!/usr/bin/env python3
"""Install skills from this checkout into an agent's skills folder. Dry run by default.

  python3 scripts/install.py router                    plan: the router only (leanest)
  python3 scripts/install.py router --apply            do it
  python3 scripts/install.py pack rag ops --apply      one or more packs
  python3 scripts/install.py all --apply --host codex  every pack, for Codex
  python3 scripts/install.py router --project . --apply  into ./.claude/skills, this project only
  python3 scripts/install.py core --project . --apply  add the working agreement to ./AGENTS.md

Skills are linked, not copied, so `git pull` updates them and the router can find the
catalog. Pass --copy for standalone copies. Nothing is ever overwritten: a destination
that already exists is reported and skipped. Without --apply nothing is changed.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
HOSTS = {"claude": ".claude/skills", "codex": ".agents/skills"}
CORE = re.compile(r"<!-- essentials:start.*?<!-- essentials:end -->", re.S)


def plan_skills(names: list[str], dest: Path, copy: bool) -> list[dict]:
    steps = []
    for name in names:
        target = dest / name
        action = "skip: already exists" if target.exists() or target.is_symlink() else ("copy" if copy else "link")
        steps.append({"skill": name, "from": str(ROOT / "skills" / name), "to": str(target), "action": action})
    return steps


def apply_skills(steps: list[dict]) -> None:
    for step in steps:
        target = Path(step["to"])
        if step["action"] == "link":
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(step["from"], target_is_directory=True)
        elif step["action"] == "copy":
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(step["from"], target, ignore=shutil.ignore_patterns("__pycache__"))


def install_core(project: Path, apply: bool) -> dict:
    core = CORE.search((ROOT / "essentials/AGENTS.md").read_text(encoding="utf-8")).group(0)
    target = project / "AGENTS.md"
    existing = target.read_text(encoding="utf-8") if target.is_file() else ""
    if "<!-- essentials:start" in existing:
        return {"file": str(target), "action": "skip: working agreement already present"}
    action = "append" if existing else "create"
    if apply:
        separator = "" if not existing else ("\n" if existing.endswith("\n") else "\n\n")
        target.write_text(existing + separator + core + "\n", encoding="utf-8")
    return {"file": str(target), "action": action, "words": len(core.split())}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["router", "pack", "all", "core"])
    parser.add_argument("packs", nargs="*", help="pack names, with `pack`")
    parser.add_argument("--host", choices=sorted(HOSTS), default="claude")
    parser.add_argument("--dest", type=Path, help="skills folder to install into (overrides --host)")
    parser.add_argument("--project", type=Path, help="project folder: with `core`, where AGENTS.md is (default: here); "
                        "with skills, install into its skills folder instead of your home folder")
    parser.add_argument("--copy", action="store_true", help="copy instead of linking")
    parser.add_argument("--apply", action="store_true", help="make the changes; without it this is a dry run")
    args = parser.parse_args()
    catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))["packs"]

    if args.what == "core":
        result = {"applied": args.apply, "core": install_core((args.project or Path(".")).resolve(), args.apply)}
        print(json.dumps(result, indent=2))
        return 0
    if args.what == "router":
        packs = ["router"]
    elif args.what == "all":
        packs = [name for name in catalog if name != "router"]
    else:
        packs = args.packs
        unknown = [name for name in packs if name not in catalog]
        if not packs or unknown:
            print(json.dumps({"error": "name one or more packs", "unknown": unknown, "packs": sorted(catalog)}, indent=2))
            return 2
    names = [skill for pack in packs for skill in catalog[pack]["skills"]]
    if args.dest and args.project:
        print(json.dumps({"error": "pass --dest or --project, not both"}, indent=2))
        return 2
    base = args.project.expanduser().resolve() if args.project else Path.home()
    dest = (args.dest or base / HOSTS[args.host]).expanduser()
    steps = plan_skills(names, dest, args.copy)
    if args.apply:
        apply_skills(steps)
    result = {"applied": args.apply, "destination": str(dest), "steps": steps}
    if not args.apply:
        result["next"] = "re-run with --apply to make these changes"
    if args.what == "router" and args.copy:
        result["note"] = "a copied router cannot find the catalog by itself: set EGECAN_SKILLS_DIR to this checkout's skills folder"
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
