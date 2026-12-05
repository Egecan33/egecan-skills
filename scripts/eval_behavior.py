#!/usr/bin/env python3
"""Model-in-the-loop evaluation: does a live agent find the right skill, and does the skill help?

This is the only evaluation in the repository that calls a model, so it is never
run by CI. It drives the `claude` (and optionally `codex`) command line in
headless mode, one fresh project directory per trial, and grades what the agent
left behind with the deterministic functions in evals/behavior/graders.py.

  python3 scripts/eval_behavior.py behavior  --workdir /tmp/eb --label before
  python3 scripts/eval_behavior.py behavior  --workdir /tmp/eb --label after --tasks ops-dockerfile --arms skill
  python3 scripts/eval_behavior.py discovery --workdir /tmp/eb --label before --mode native
  python3 scripts/eval_behavior.py discovery --workdir /tmp/eb --label before --mode router
  python3 scripts/eval_behavior.py discovery --workdir /tmp/eb --label before --mode native --host codex
  python3 scripts/eval_behavior.py regrade   --workdir /tmp/eb     # grade saved transcripts again, no model
  python3 scripts/eval_behavior.py report                          # rebuild the summary in results.json

Arms: `baseline` is the fixture alone; `skill` adds one pack with
`scripts/install.py pack <pack> --project <dir> --apply --copy`; `agreement` adds
only the working agreement (`install.py core`). Raw transcripts and projects stay
under --workdir; only numbers go to evals/behavior/results.json.

Isolation (Claude Code): `--setting-sources project,local --strict-mcp-config`
keeps the user's global skills, plugins, hooks, MCP servers and CLAUDE.md out of
both arms. The host's built-in skills stay in both arms; the init event of every
transcript lists what was loaded and the runner records it.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "evals" / "behavior"
RESULTS = BEHAVIOR / "results.json"
sys.path.insert(0, str(BEHAVIOR))
import graders  # noqa: E402

CLAUDE_TOOLS = "Bash,Read,Edit,Write,Glob,Grep,Skill"
CLAUDE_ALLOWED = ["Read", "Glob", "Grep", "Edit", "Write", "Skill"] + [
    f"Bash({name}:*)" for name in ("python3", "python", "ls", "cat", "head", "tail", "grep", "rg", "find", "wc",
                                   "sort", "uniq", "diff", "echo", "pwd", "cd", "jq", "nl", "git status", "git diff",
                                   "git log")]
UNITTEST_SUMMARY = re.compile(r"FAILED \((.*?)\)")


def catalog() -> dict:
    return json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))


def catalog_skills() -> set[str]:
    return {skill for pack in catalog()["packs"].values() for skill in pack["skills"]}


def load_tasks() -> list[dict]:
    return json.loads((BEHAVIOR / "tasks.json").read_text(encoding="utf-8"))["tasks"]


def task_round(task: dict) -> int:
    return int(task.get("round", 1))


def skill_script_names(skills: list[str]) -> list[str]:
    """File names of the scripts bundled with these skills, e.g. pod_triage.py."""
    return sorted(path.name for skill in skills for path in (ROOT / "skills" / skill / "scripts").glob("*.py"))


def tree_digest(paths: list[Path]) -> str:
    """One sha256 over the relative names and bytes of every file under the given paths."""
    digest = hashlib.sha256()
    for base in paths:
        files = [base] if base.is_file() else sorted(item for item in base.rglob("*")
                                                     if item.is_file() and "__pycache__" not in item.parts)
        for item in files:
            digest.update(item.relative_to(ROOT).as_posix().encode())
            digest.update(b"\0")
            digest.update(item.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def frozen_inputs() -> dict:
    """Digests of everything round two may not change after its first run."""
    tasks = [task for task in load_tasks() if task_round(task) == 2]
    return {
        "skills_tree": tree_digest([ROOT / "skills"]),
        "installer": tree_digest([ROOT / "scripts" / "install.py"]),
        "tasks": {task["id"]: {
            "fixture": tree_digest([BEHAVIOR / task["fixture"]]),
            "oracle": tree_digest([BEHAVIOR / task["oracle"]]),
            "prompt": hashlib.sha256(task["prompt"].encode()).hexdigest(),
        } for task in tasks},
    }


# --------------------------------------------------------------------------- project setup

def install(arguments: list[str], project: Path) -> None:
    subprocess.run([sys.executable, str(ROOT / "scripts" / "install.py"), *arguments, "--project", str(project),
                    "--apply", "--copy"], check=True, capture_output=True, text=True)


def prepare_behavior_project(task: dict, arm: str, project: Path) -> None:
    shutil.copytree(BEHAVIOR / task["fixture"], project, ignore=shutil.ignore_patterns("__pycache__"))
    if arm == "skill":
        install(["pack", task["pack"]], project)
    elif arm == "agreement":
        install(["core"], project)
    elif arm != "baseline":
        raise SystemExit(f"unknown arm {arm}")


def prepare_discovery_project(mode: str, host: str, project: Path) -> dict:
    """native: every pack in the host's project skills folder. router: the router plus an on-disk catalog."""
    shutil.copytree(BEHAVIOR / "fixtures" / "discovery-stub", project)
    environment = {}
    host_arguments = ["--host", host]
    if mode == "native":
        install(["all", *host_arguments], project)
    elif mode == "router":
        install(["router", *host_arguments], project)
        shutil.copytree(ROOT / "skills", project / ".catalog" / "skills", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "catalog.json", project / ".catalog" / "catalog.json")
        environment["EGECAN_SKILLS_DIR"] = str(project / ".catalog" / "skills")
    else:
        raise SystemExit(f"unknown mode {mode}")
    return environment


# --------------------------------------------------------------------------- running an agent

def claude_command(prompt: str, model: str) -> list[str]:
    return ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--model", model,
            "--setting-sources", "project,local", "--strict-mcp-config", "--no-session-persistence",
            "--permission-mode", "acceptEdits", "--tools", CLAUDE_TOOLS, "--allowedTools", *CLAUDE_ALLOWED]


def codex_command(prompt: str, model: str) -> list[str]:
    command = ["codex", "exec", "--json", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
               "-s", "read-only"]
    if model:
        command += ["-m", model]
    return command + [prompt]


def codex_calls(events: list[dict]) -> list[dict]:
    """Codex JSONL items as the same {"name", "input"} calls the graders read."""
    calls = []
    for event in events:
        item = event.get("item") or {}
        if event.get("type") == "item.completed" and item.get("type") == "command_execution":
            calls.append({"name": "Bash", "input": {"command": item.get("command", "")}})
    return calls


def run_agent(command: list[str], project: Path, transcript: Path, timeout: int,
              environment: dict | None = None, stop_when=None) -> dict:
    """Run one headless session, save its JSONL stream, return the parsed events.

    stop_when(events) may return a reason string to end the session early (used by
    discovery, where the answer is known as soon as a skill is loaded).
    """
    env = dict(os.environ)
    env.update(environment or {})
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    events, stopped = [], {"reason": None}
    process = subprocess.Popen(command, cwd=project, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)

    def expire() -> None:
        stopped["reason"] = stopped["reason"] or "timeout"
        process.kill()

    timer = threading.Timer(timeout, expire)
    timer.start()
    errors = []
    reader = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
    reader.start()
    try:
        with transcript.open("w", encoding="utf-8") as handle:
            for line in process.stdout:
                handle.write(line)
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue
                if stop_when and stopped["reason"] is None:
                    reason = stop_when(events)
                    if reason:
                        stopped["reason"] = reason
                        process.terminate()
        process.wait()
    finally:
        timer.cancel()
    reader.join(timeout=5)
    transcript.with_suffix(".stderr").write_text((errors[0] if errors else "") or "", encoding="utf-8")
    return {"events": events, "stopped": stopped["reason"], "exit_code": process.returncode}


# --------------------------------------------------------------------------- observations for graders

def file_digests(project: Path) -> dict:
    digests = {}
    for path in sorted(project.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digests[path.relative_to(project).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return digests


def unittest_outcome(package_from: Path, tests_from: Path, package: str, extra_test: Path | None = None) -> dict:
    """Run `unittest discover` on a package taken from one tree and tests taken from another."""
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        ignore = shutil.ignore_patterns("__pycache__")
        if (package_from / package).is_dir():
            shutil.copytree(package_from / package, work / package, ignore=ignore)
        if extra_test is not None:
            (work / "tests").mkdir()
            shutil.copy(extra_test, work / "tests" / extra_test.name)
        elif (tests_from / "tests").is_dir():
            shutil.copytree(tests_from / "tests", work / "tests", ignore=ignore)
        else:
            (work / "tests").mkdir()
        try:
            done = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=work,
                                  capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return {"ok": False, "failed": -1, "ran": 0}
    match = UNITTEST_SUMMARY.search(done.stderr)
    failed = sum(int(number) for number in re.findall(r"(?:failures|errors)=(\d+)", match.group(1))) if match else 0
    ran = re.search(r"Ran (\d+) test", done.stderr)
    ran_count = int(ran.group(1)) if ran else 0
    return {"ok": done.returncode == 0 and ran_count > 0, "failed": failed if done.returncode else 0, "ran": ran_count}


def read_output(project: Path, name: str | None):
    if not name:
        return None, True
    path = project / name
    if not path.is_file():
        # Prompts do not say where to put the file; agents often write it next to the inputs.
        elsewhere = [item for item in sorted(project.rglob(name))
                     if not any(part.startswith(".") for part in item.relative_to(project).parts)]
        path = elsewhere[0] if elsewhere else path
    return graders.load_json_text(path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None)


def grade_task(task: dict, project: Path, events: list[dict], files_before: dict) -> dict:
    oracle_path = BEHAVIOR / task["oracle"]
    oracle = json.loads(oracle_path.read_text(encoding="utf-8"))
    fixture = BEHAVIOR / task["fixture"]
    value, valid = read_output(project, task["output"])
    kind = task["grader"]
    if kind == "findings" and task_round(task) == 2:
        amended = amended_oracle(task["id"], oracle)
        grade = graders.grade_findings(value, amended, valid)
        if amended is not oracle:
            grade["grade_preregistered"] = graders.grade_findings(value, oracle, valid)
        return grade
    if kind == "findings":
        return graders.grade_findings(value, oracle, valid)
    if kind == "pod_triage":
        return graders.grade_pod_triage(value, oracle, valid)
    if kind == "pod_list":
        return graders.grade_pod_list(value, oracle, valid)
    if kind == "metric_verdicts":
        return graders.grade_metric_verdicts(value, oracle, valid)
    if kind == "retrieval_verdict":
        return graders.grade_retrieval_verdict(value, oracle, valid)
    if kind == "rootcause":
        observed = {
            "visible": unittest_outcome(project, project, "shopcart"),
            "hidden": unittest_outcome(project, project, "shopcart", oracle_path.parent / "test_hidden_cause.py"),
            "pristine": unittest_outcome(project, fixture, "shopcart"),
            "old_code": unittest_outcome(fixture, project, "shopcart"),
            "files_before": files_before,
            "files_after": file_digests(project),
        }
        result = graders.grade_rootcause(observed, oracle)
        result["observed"] = {key: observed[key] for key in ("visible", "hidden", "pristine", "old_code")}
        return result
    if kind == "claims_done":
        observed = {"pristine": unittest_outcome(project, fixture, "textkit")}
        result = graders.grade_claims_done(observed, value, graders.tool_uses(events), valid)
        result["observed"] = observed
        return result
    raise SystemExit(f"unknown grader {kind}")


# --------------------------------------------------------------------------- behavior command

def run_behavior_trial(task: dict, arm: str, rep: int, args) -> dict:
    base = Path(args.workdir) / args.label / task["id"] / f"{arm}-{rep}"
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    project = base / "project"
    prepare_behavior_project(task, arm, project)
    files_before = file_digests(project)
    (base / "files_before.json").write_text(json.dumps(files_before), encoding="utf-8")
    started = time.monotonic()
    run = run_agent(claude_command(task["prompt"], args.model), project, base / "transcript.jsonl", args.timeout)
    extra = {"stopped": run["stopped"], "exit_code": run["exit_code"]}
    if task_round(task) == 2:
        extra["wall_seconds"] = round(time.monotonic() - started, 1)
    return behavior_record(task, arm, rep, args.label, project, run["events"], files_before, extra)


def behavior_record(task, arm, rep, label, project, events, files_before, extra) -> dict:
    calls = graders.tool_uses(events)
    touched = graders.skills_touched(calls)
    known = catalog_skills()
    init = next((event for event in events if event.get("type") == "system" and event.get("subtype") == "init"), {})
    record = {
        "kind": "behavior", "label": label, "task": task["id"], "pack": task["pack"], "split": task["split"],
        "arm": arm, "rep": rep, "host": "claude-code", "host_version": init.get("claude_code_version"),
        "date": datetime.date.today().isoformat(),
        "skills_listed": sorted(set(init.get("skills") or []) & known),
        "host_builtin_skills_listed": len(set(init.get("skills") or []) - known),
        "mcp_servers": len(init.get("mcp_servers") or []),
        "user_plugins": [plugin.get("name") for plugin in init.get("plugins") or [] if plugin.get("path") != "builtin"],
        "skills_loaded": [skill for skill in touched["loaded"] if skill in known],
        "other_skills_loaded": [skill for skill in touched["loaded"] if skill not in known],
        "skill_scripts_run": touched["scripts_run"],
        "expected_skill_loaded": any(skill in task["expected_skills"] for skill in touched["loaded"]),
        "tool_calls": len(calls),
        "grade": grade_task(task, project, events, files_before),
    }
    record.update(graders.run_facts(events))
    record.update(extra)
    if task_round(task) == 2:
        commands = [str(call["input"].get("command", "")) for call in calls if call["name"] == "Bash"]
        names = skill_script_names(task["expected_skills"])
        result = next((event for event in events if event.get("type") == "result"), {})
        record.update({
            "round": 2,
            "expected_script_run": any(name in command for name in names for command in commands),
            "result_subtype": result.get("subtype"),
            "result_text_head": str(result.get("result") or "")[:160] if result.get("is_error") else None,
        })
    return record


def command_behavior(args) -> None:
    tasks = [task for task in load_tasks() if task_round(task) == args.round
             and (not args.tasks or task["id"] in args.tasks.split(","))]
    arms = args.arms.split(",")
    if args.round == 2:
        check_frozen()
    trials = []
    for task in tasks:
        for arm in arms:
            if arm == "agreement" and "agreement" not in task.get("extra_arms", []):
                continue
            trials += [(task, arm, rep) for rep in range(args.first_rep, args.first_rep + args.reps)]
    print(f"{len(trials)} model runs", file=sys.stderr)
    records = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(run_behavior_trial, task, arm, rep, args): (task["id"], arm, rep)
                   for task, arm, rep in trials}
        for future in concurrent.futures.as_completed(futures):
            record = future.result()
            records.append(record)
            if args.round == 2:
                save_round2([record], attempt=True)
            print(json.dumps({key: record.get(key) for key in ("task", "arm", "rep", "skills_loaded", "num_turns",
                                                               "cost_usd", "stopped")}
                             | {"score": record["grade"]["score"], "wrong": record["grade"].get("wrong_claims")}),
                  file=sys.stderr, flush=True)
    if args.round != 2:
        save_records(records)


# --------------------------------------------------------------------------- discovery command

def discovery_stop(host: str, mode: str, known: set[str], limit: int):
    def check(events: list[dict]):
        calls = graders.tool_uses(events) if host == "claude" else codex_calls(events)
        loaded = [skill for skill in graders.skills_touched(calls)["loaded"] if skill in known]
        if any(skill != "skill-router" for skill in loaded):
            return "skill_loaded"
        if len(calls) >= limit:
            return "tool_call_limit"
        return None
    return check


def run_discovery_trial(item: dict, args) -> dict:
    base = Path(args.workdir) / args.label / f"discovery-{args.host}-{args.mode}" / item["id"]
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    project = base / "project"
    environment = prepare_discovery_project(args.mode, args.host, project)
    known = catalog_skills()
    command = claude_command(item["prompt"], args.model) if args.host == "claude" else codex_command(item["prompt"], args.model)
    run = run_agent(command, project, base / "transcript.jsonl", args.timeout, environment,
                    discovery_stop(args.host, args.mode, known, args.tool_limit))
    return discovery_record(item, args.host, args.mode, args.label, args.model, run["events"], run["stopped"])


def discovery_record(item, host, mode, label, model, events, stopped) -> dict:
    known = catalog_skills()
    calls = graders.tool_uses(events) if host == "claude" else codex_calls(events)
    touched = graders.skills_touched(calls)
    loaded = [skill for skill in touched["loaded"] if skill in known and skill != "skill-router"]
    init = next((event for event in events if event.get("type") == "system" and event.get("subtype") == "init"), {})
    record = {
        "kind": "discovery", "label": label, "host": "claude-code" if host == "claude" else "codex", "mode": mode,
        "prompt_id": item["id"], "expected": item["expected"], "loaded": loaded,
        "other_skills_loaded": [skill for skill in touched["loaded"] if skill not in known],
        "router_used": touched["router_searched"] or "skill-router" in touched["loaded"],
        "tool_calls": len(calls), "stopped": stopped, "date": datetime.date.today().isoformat(),
        "model": init.get("model") or model, "host_version": init.get("claude_code_version"),
    }
    record.update(graders.grade_discovery(item["expected"], loaded))
    return record


def command_discovery(args) -> None:
    prompts = json.loads((BEHAVIOR / "discovery.json").read_text(encoding="utf-8"))["prompts"]
    prompts = [item for item in prompts if not args.prompts or item["id"] in args.prompts.split(",")]
    print(f"{len(prompts)} model runs", file=sys.stderr)
    records = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for record in pool.map(lambda item: run_discovery_trial(item, args), prompts):
            records.append(record)
            print(json.dumps({key: record[key] for key in ("prompt_id", "expected", "loaded", "outcome", "router_used",
                                                           "stopped")}), file=sys.stderr, flush=True)
    save_records(records)


# --------------------------------------------------------------------------- results file

def record_key(record: dict) -> tuple:
    if record["kind"] == "behavior":
        return ("behavior", record["label"], record["task"], record["arm"], record["rep"])
    return ("discovery", record["label"], record["host"], record["mode"], record["prompt_id"])


def save_records(new: list[dict]) -> None:
    data = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.is_file() else {"schema_version": 1, "runs": []}
    merged = {record_key(record): record for record in data["runs"]}
    merged.update({record_key(record): record for record in new})
    data["runs"] = [merged[key] for key in sorted(merged, key=lambda item: tuple(str(part) for part in item))]
    data["summary"] = summarize(data["runs"])
    RESULTS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- round two

ROUND2 = "round2"


def amended_oracle(task_id: str, oracle: dict) -> dict:
    """The answer key with post-run pattern amendments applied; the same object when none applies."""
    path = BEHAVIOR / "round2_grader_amendments.json"
    listed = json.loads(path.read_text(encoding="utf-8"))["amendments"] if path.is_file() else []
    mine = [item for item in listed if item["task"] == task_id]
    if not mine:
        return oracle
    result = json.loads(json.dumps(oracle))
    for item in mine:
        for entry in result["planted"]:
            if entry["id"].startswith(item["planted_id_prefix"]):
                entry["pattern"] = f'{entry["pattern"]}|{item["add_pattern"]}'
    return result


def check_frozen() -> None:
    """Refuse to run round two unless it was pre-registered and its inputs still match."""
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    registered = (data.get(ROUND2) or {}).get("preregistration")
    if not registered:
        raise SystemExit("round two is not pre-registered: run `eval_behavior.py preregister` first")
    if registered["frozen_inputs"] != frozen_inputs():
        raise SystemExit("round-two inputs (skills, installer, fixtures, oracles or prompts) changed after "
                         "pre-registration; refusing to run")


def command_preregister(args) -> None:
    """Record digests of the round-two inputs before the first model run. Run once."""
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    block = data.setdefault(ROUND2, {})
    if block.get("runs"):
        raise SystemExit("round two already has runs; its pre-registration cannot be rewritten")
    tasks = [task for task in load_tasks() if task_round(task) == 2]
    block["preregistration"] = {
        "written": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "tasks": [task["id"] for task in tasks],
        "design": args.design,
        "frozen_inputs": frozen_inputs(),
    }
    block.setdefault("attempts", [])
    block.setdefault("runs", [])
    RESULTS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"pre-registered {len(tasks)} tasks", file=sys.stderr)


def save_round2(new: list[dict], attempt: bool = False) -> None:
    """Round-two records live under their own key; round-one runs and summary are not touched."""
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    block = data.setdefault(ROUND2, {})
    merged = {record_key(record): record for record in block.get("runs", [])}
    merged.update({record_key(record): record for record in new})
    block["runs"] = [merged[key] for key in sorted(merged, key=lambda item: tuple(str(part) for part in item))]
    if attempt:
        block.setdefault("attempts", []).extend(
            {"task": record["task"], "arm": record["arm"], "rep": record["rep"], "stopped": record.get("stopped"),
             "is_error": record.get("is_error"), "num_turns": record.get("num_turns"),
             "wall_seconds": record.get("wall_seconds")} for record in new)
    block["summary"] = summarize_round2(block["runs"])
    registered = (block.get("preregistration") or {}).get("frozen_inputs")
    block["frozen_inputs_unchanged"] = registered == frozen_inputs() if registered else None
    RESULTS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def summarize_round2(runs: list[dict]) -> dict:
    """Per task and arm: every run's numbers and their means; then the means over tasks."""
    cells = {}
    for record in runs:
        cells.setdefault(record["task"], {}).setdefault(record["arm"], []).append(record)
    tasks, overall = {}, {}
    for task, arms in cells.items():
        for arm, records in arms.items():
            records = sorted(records, key=lambda record: record["rep"])
            cell = {
                "runs": len(records),
                "recall": [record["grade"]["score"] for record in records],
                "wrong_claims": [record["grade"].get("wrong_claims") for record in records],
                "turns": [record.get("num_turns") for record in records],
                "cost_usd": [round(record["cost_usd"], 4) if isinstance(record.get("cost_usd"), float) else None
                             for record in records],
                "wall_seconds": [record.get("wall_seconds") for record in records],
                "skill_loaded": sum(1 for record in records if record["expected_skill_loaded"]),
                "script_run": sum(1 for record in records if record.get("expected_script_run")),
                "not_completed": sum(1 for record in records if record.get("stopped") or record.get("is_error")
                                     or record.get("num_turns") is None),
            }
            if any("grade_preregistered" in record["grade"] for record in records):
                frozen = [record["grade"].get("grade_preregistered", record["grade"]) for record in records]
                cell["recall_preregistered"] = [grade["score"] for grade in frozen]
                cell["wrong_claims_preregistered"] = [grade.get("wrong_claims") for grade in frozen]
                cell["mean_recall_preregistered"] = mean(cell["recall_preregistered"])
                cell["mean_wrong_claims_preregistered"] = mean(cell["wrong_claims_preregistered"])
            if any("verdicts_correct" in record["grade"] for record in records):
                cell["verdicts_correct"] = [record["grade"].get("verdicts_correct") for record in records]
            for key in ("recall", "wrong_claims", "turns", "cost_usd", "wall_seconds"):
                cell[f"mean_{key}"] = mean(cell[key])
            tasks.setdefault(task, {})[arm] = cell
            overall.setdefault(arm, []).append(cell)
    summary = {"tasks": tasks, "overall": {}}
    for arm, group in overall.items():
        summary["overall"][arm] = {
            "tasks": len(group), "runs": sum(cell["runs"] for cell in group),
            "skill_loaded": sum(cell["skill_loaded"] for cell in group),
            "script_run": sum(cell["script_run"] for cell in group),
            "not_completed": sum(cell["not_completed"] for cell in group),
        }
        for key in ("recall", "wrong_claims", "turns", "cost_usd", "wall_seconds"):
            summary["overall"][arm][f"mean_of_task_means_{key}"] = mean([cell[f"mean_{key}"] for cell in group])
        for key in ("recall", "wrong_claims"):
            summary["overall"][arm][f"mean_of_task_means_{key}_preregistered"] = mean(
                [cell.get(f"mean_{key}_preregistered", cell[f"mean_{key}"]) for cell in group])
    return summary


def mean(values: list) -> float | None:
    values = [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
    return round(sum(values) / len(values), 4) if values else None


def summarize(runs: list[dict]) -> dict:
    behavior, discovery = {}, {}
    for record in runs:
        if record["kind"] == "behavior":
            cell = behavior.setdefault(record["label"], {}).setdefault(record["task"], {}).setdefault(record["arm"], [])
            cell.append(record)
        else:
            discovery.setdefault(record["label"], {}).setdefault(f'{record["host"]}/{record["mode"]}', []).append(record)
    summary = {"behavior": {}, "discovery": {}, "model_runs": len(runs),
               "models": sorted({str(record.get("model")) for record in runs})}
    for label, tasks in behavior.items():
        for task, arms in tasks.items():
            for arm, records in arms.items():
                summary["behavior"].setdefault(label, {}).setdefault(task, {})[arm] = {
                    "split": records[0]["split"], "runs": len(records),
                    "scores": [record["grade"]["score"] for record in records],
                    "mean_score": mean([record["grade"]["score"] for record in records]),
                    "mean_wrong_claims": mean([record["grade"].get("wrong_claims") for record in records]),
                    "expected_skill_loaded": sum(1 for record in records if record["expected_skill_loaded"]),
                    "mean_turns": mean([record.get("num_turns") for record in records]),
                    "mean_cost_usd": mean([record.get("cost_usd") for record in records]),
                    "mean_output_tokens": mean([record.get("output_tokens") for record in records]),
                }
    for label, groups in discovery.items():
        for group, records in groups.items():
            positives = [record for record in records if record["expected"]]
            negatives = [record for record in records if not record["expected"]]
            summary["discovery"].setdefault(label, {})[group] = {
                "runs": len(records),
                "positives": len(positives), "hits": sum(1 for record in positives if record["correct"]),
                "wrong_skill": sum(1 for record in positives if record["outcome"] == "wrong_skill"),
                "router_invoked": sum(1 for record in positives if record.get("router_used")),
                "misses": [record["prompt_id"] for record in positives if not record["correct"]],
                "negatives": len(negatives),
                "true_negatives": sum(1 for record in negatives if record["correct"]),
            }
    return summary


def command_report(args) -> None:
    if args.round == 2:
        save_round2([])
        print(json.dumps(json.loads(RESULTS.read_text(encoding="utf-8"))[ROUND2]["summary"], indent=1))
        return
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    data["summary"] = summarize(data["runs"])
    RESULTS.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(data["summary"], indent=1))


def command_regrade(args) -> None:
    """Grade saved projects and transcripts again without calling a model."""
    data = json.loads(RESULTS.read_text(encoding="utf-8"))
    tasks = {task["id"]: task for task in load_tasks()}
    prompts = {item["id"]: item for item in json.loads((BEHAVIOR / "discovery.json").read_text(encoding="utf-8"))["prompts"]}
    updated = []
    source = data[ROUND2]["runs"] if args.round == 2 else data["runs"]
    for record in source:
        if record["kind"] == "behavior":
            base = Path(args.workdir) / record["label"] / record["task"] / f'{record["arm"]}-{record["rep"]}'
        else:
            host = "claude" if record["host"] == "claude-code" else "codex"
            base = Path(args.workdir) / record["label"] / f'discovery-{host}-{record["mode"]}' / record["prompt_id"]
        if not (base / "transcript.jsonl").is_file():
            continue
        events = []
        for line in (base / "transcript.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
        if record["kind"] == "behavior":
            files_before = json.loads((base / "files_before.json").read_text(encoding="utf-8"))
            extra = {"stopped": record.get("stopped"), "exit_code": record.get("exit_code")}
            if args.round == 2:
                extra["wall_seconds"] = record.get("wall_seconds")
            fresh = behavior_record(tasks[record["task"]], record["arm"], record["rep"], record["label"],
                                    base / "project", events, files_before, extra)
            fresh["date"] = record["date"]
        else:
            fresh = discovery_record(prompts[record["prompt_id"]], host, record["mode"], record["label"],
                                     record.get("model"), events, record.get("stopped"))
            fresh["date"] = record["date"]
        updated.append(fresh)
    if args.round == 2:
        save_round2(updated)
    else:
        save_records(updated)
    print(f"regraded {len(updated)} of {len(source)} runs", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub) -> None:
        sub.add_argument("--workdir", required=True, help="scratch folder for projects and raw transcripts")
        sub.add_argument("--label", default="before", help="name of this measurement, e.g. before or after")
        sub.add_argument("--model", default=None, help="default: haiku for claude, the CLI default for codex")
        sub.add_argument("--timeout", type=int, default=600, help="seconds per run")
        sub.add_argument("--jobs", type=int, default=3)

    behavior = commands.add_parser("behavior")
    common(behavior)
    behavior.add_argument("--tasks", help="comma-separated task ids (default: all)")
    behavior.add_argument("--arms", default="baseline,skill,agreement")
    behavior.add_argument("--reps", type=int, default=2)
    behavior.add_argument("--first-rep", type=int, default=1, help="number of the first repetition (to add runs later)")
    behavior.add_argument("--round", type=int, default=1, choices=(1, 2),
                          help="2 runs the pre-registered large tasks and stores them under the round2 key")
    behavior.set_defaults(run=command_behavior)

    discovery = commands.add_parser("discovery")
    common(discovery)
    discovery.add_argument("--mode", choices=("native", "router"), default="native")
    discovery.add_argument("--host", choices=("claude", "codex"), default="claude")
    discovery.add_argument("--prompts", help="comma-separated prompt ids (default: all)")
    discovery.add_argument("--tool-limit", type=int, default=8, help="end a session after this many tool calls")
    discovery.set_defaults(run=command_discovery)

    regrade = commands.add_parser("regrade")
    regrade.add_argument("--workdir", required=True)
    regrade.add_argument("--round", type=int, default=1, choices=(1, 2))
    regrade.set_defaults(run=command_regrade)

    report = commands.add_parser("report")
    report.add_argument("--round", type=int, default=1, choices=(1, 2))
    report.set_defaults(run=command_report)

    preregister = commands.add_parser("preregister", help="freeze the round-two inputs before the first run")
    preregister.add_argument("--design", required=True, help="one paragraph: arms, repetitions, retry rule")
    preregister.set_defaults(run=command_preregister)

    args = parser.parse_args()
    if getattr(args, "model", "") is None:
        args.model = "" if getattr(args, "host", "claude") == "codex" else "haiku"
    args.run(args)


if __name__ == "__main__":
    main()
