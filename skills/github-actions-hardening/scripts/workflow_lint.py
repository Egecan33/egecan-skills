#!/usr/bin/env python3
"""Lint GitHub Actions workflow files for common security and reliability gaps.

Checks
  OPS-GHA-001  third-party action (or docker:// image) not pinned to a full commit SHA or digest
  OPS-GHA-002  actions/* or github/* action not pinned to a full commit SHA (lower severity)
  OPS-GHA-003  no workflow-level `permissions` and at least one job without its own
  OPS-GHA-004  `permissions: write-all`
  OPS-GHA-005  `pull_request_target` combined with a checkout of the pull request head
               (a head `ref:`, `allow-unsafe-pr-checkout: true`, or `gh pr checkout` in a script)
  OPS-GHA-006  `pull_request_target` trigger present (info, when 005 did not fire)
  OPS-GHA-007  untrusted `${{ github.event.* }}` value interpolated in a `run:` block
               (or in the `script:` input of actions/github-script)
  OPS-GHA-008  job without `timeout-minutes`
  OPS-GHA-009  actions/checkout without `persist-credentials: false`
  OPS-GHA-010  `self-hosted` runner in a workflow triggered by pull requests

How it reads the file: an indentation-aware line scanner, not a YAML
parser. It tracks block mappings, block sequences (including the compact
form where `-` sits at the parent key's indent), block scalars (`|`, `>`)
and single-line flow collections (`[a, b]`, `{a: b}`).

Limits: anchors and aliases, multi-line flow collections, multi-line plain
or quoted scalars, tabs and keys that contain `: ` are not understood, so a
workflow that relies on them can be under-reported. Expressions are matched
as text: bracket notation such as github.event['issue']['title'] and values
laundered through `env:` at job level and then re-expanded by a shell are
not followed. Runner groups cannot be told apart from hosted runners. The
script reads workflow files only: it does not resolve actions, check that a
SHA exists, look inside composite or reusable workflows, or read repository
settings such as the default token permission.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
BLOCK_HEADER = re.compile(r"^[|>][+-]?\d*[+-]?$")
FULL_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
DOCKER_DIGEST = re.compile(r"@sha256:[0-9a-fA-F]{64}$")
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}")
UNTRUSTED = re.compile(
    r"github\.event\.(?:issue\.(?:title|body)"
    r"|pull_request\.(?:title|body|head\.ref|head\.label|head\.repo\.default_branch)"
    r"|comment\.body|review\.body|review_comment\.body|discussion\.(?:title|body)"
    r"|head_commit\.(?:message|author\.(?:name|email))"
    r"|commits\b.*\.(?:message|author\.(?:name|email))"
    r"|pages\b.*\.page_name"
    r"|workflow_run\.(?:head_branch|display_title|head_commit\.message))"
    r"|github\.head_ref")
HEAD_REF = re.compile(
    r"github\.event\.pull_request\.head\.(?:sha|ref|repo)|github\.head_ref|refs/pull/"
    r"|github\.event\.(?:pull_request\.)?number|merge_commit_sha")
SHELL_PR_CHECKOUT = re.compile(r"\bgh\s+pr\s+checkout\b|\bgit\s+(?:fetch|pull)\b[^\n]*\bpull/")
CHECKOUT = re.compile(r"^actions/checkout@", re.IGNORECASE)
GITHUB_SCRIPT = re.compile(r"^actions/github-script@", re.IGNORECASE)


class InputError(Exception):
    pass


def read_text(path):
    try:
        if path == "-":
            return sys.stdin.read().removeprefix("\ufeff")
        with open(path, "r", encoding="utf-8-sig") as handle:  # a UTF-8 byte order mark is not content
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read {path}: {error}")


def strip_comment(text):
    quote = None
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'" and (index == 0 or not text[index - 1].isalnum()):
            quote = char  # an apostrophe inside a word, as in it's, opens nothing
        elif char == "#" and (index == 0 or text[index - 1].isspace()):
            return text[:index].rstrip()
    return text.rstrip()


def find_colon(text):
    """Index of the key/value colon, or -1 when the line is a plain scalar."""
    quote = None
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == ":" and (index + 1 == len(text) or text[index + 1].isspace()):
            return index
        elif char in "{[" and index == 0:
            return -1
    return -1


def unquote(text):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    return text


def split_flow(text):
    """Split the inside of a single-line flow collection on top-level commas."""
    parts, depth, quote, current = [], 0, None, ""
    for char in text:
        if quote:
            current += char
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
            current += char
        elif char in "[{":
            depth += 1
            current += char
        elif char in "]}":
            depth -= 1
            current += char
        elif char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())
    return parts


def scan(text):
    """Return entries: dicts with line, path (tuple), key, value, items and block."""
    lines = text.splitlines()
    entries, stack, counters = [], [], {}
    index = 0

    def path():
        return tuple(name for _, name, _ in stack)

    def add(line, key, value, block=None):
        entry = {"line": line, "path": path() + ((key,) if key is not None else ()),
                 "key": key, "value": value, "items": None, "block": block}
        if isinstance(value, str) and value.startswith("[") and value.endswith("]"):
            entry["items"] = [unquote(part) for part in split_flow(value[1:-1])]
        entries.append(entry)
        if isinstance(value, str) and value.startswith("{") and value.endswith("}") and key is not None:
            for part in split_flow(value[1:-1]):
                colon = find_colon(part)
                if colon > 0:
                    child = unquote(part[:colon])
                    entries.append({"line": line, "path": entry["path"] + (child,), "key": child,
                                    "value": part[colon + 1:].strip(), "items": None, "block": None})
        return entry

    while index < len(lines):
        raw = lines[index]
        number = index + 1
        index += 1
        if not raw.strip() or raw.lstrip().startswith("#") or raw.strip() in ("---", "..."):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        content = strip_comment(raw.strip())
        if not content:
            continue
        while content == "-" or content.startswith("- "):
            while stack and (stack[-1][0] > indent or (stack[-1][0] == indent and stack[-1][2])):
                stack.pop()
            parent = path()
            counters[parent] = counters.get(parent, -1) + 1
            stack.append((indent, f"[{counters[parent]}]", True))
            rest = content[1:]
            content = rest.lstrip()
            indent += 1 + len(rest) - len(content)
        if not content:
            continue
        colon = find_colon(content)
        if colon <= 0:
            add(number, None, unquote(content))
            continue
        key = unquote(content[:colon])
        value = content[colon + 1:].strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if BLOCK_HEADER.match(value):
            block = []
            while index < len(lines):
                following = lines[index]
                if following.strip() and len(following) - len(following.lstrip(" ")) <= indent:
                    break
                block.append((index + 1, following.strip()))
                index += 1
            add(number, key, "\n".join(text for _, text in block), block)
        elif value == "":
            add(number, key, None)
            stack.append((indent, key, False))
            counters[path()] = -1
        else:
            add(number, key, value)
    return entries


def finding(check, severity, source, line, message, fix):
    return {"id": check, "severity": severity, "where": f"{source}:{line}", "message": message, "fix": fix,
            "_line": line}


def collect(entries):
    """Derive triggers, top-level permissions and the job table from scanned entries."""
    triggers, top_permissions, jobs = {}, None, {}
    for entry in entries:
        path, key = entry["path"], entry["key"]
        if not path:
            continue
        if path == ("on",):
            if entry["items"] is not None:
                for item in entry["items"]:
                    triggers.setdefault(item, entry["line"])
            elif entry["value"]:
                triggers.setdefault(unquote(entry["value"]), entry["line"])
        elif path[0] == "on" and len(path) == 2:
            name = key if key is not None else entry["value"]
            if name and not str(name).startswith("["):
                triggers.setdefault(str(name), entry["line"])
        elif path == ("permissions",):
            top_permissions = entry
        elif path[0] == "jobs" and len(path) >= 2 and not path[1].startswith("["):
            job = jobs.setdefault(path[1], {"line": entry["line"], "attrs": {}, "steps": {}, "runs_on": []})
            if len(path) == 2 and key is not None:
                job["line"] = entry["line"]
            if len(path) == 3 and key is not None:
                job["attrs"][key] = entry
            if len(path) >= 3 and path[2] == "runs-on":
                job["runs_on"].append(entry)
            if len(path) >= 5 and path[2] == "steps" and path[3].startswith("["):
                step = job["steps"].setdefault(path[3], {"line": entry["line"], "attrs": {}, "with": {}})
                if len(path) == 5 and key is not None:
                    step["attrs"][key] = entry
                if len(path) == 6 and path[4] == "with" and key is not None:
                    step["with"][key] = entry
    return triggers, top_permissions, jobs


def text_lines(entry):
    if entry["block"] is not None:
        return entry["block"]
    return [(entry["line"], entry["value"] or "")]


def check_uses(entry, source, results):
    value = unquote(entry["value"] or "")
    if not value or value.startswith("./") or value.startswith("../"):
        return
    if value.startswith("docker://"):
        if not DOCKER_DIGEST.search(value):
            results.append(finding("OPS-GHA-001", "medium", source, entry["line"],
                                   f"{value} is a container image reference without a digest",
                                   "Pin it as docker://image@sha256:<digest>."))
        return
    name, _, ref = value.partition("@")
    if FULL_SHA.match(ref):
        return
    owner = name.split("/", 1)[0].lower()
    shown = f"{value} is pinned to {'a mutable ref' if ref else 'nothing'}, not a full commit SHA"
    fix = "Pin to the 40-character commit SHA and keep the version in a trailing comment, for example `uses: owner/action@<sha> # v1`."
    if owner in ("actions", "github"):
        results.append(finding("OPS-GHA-002", "low", source, entry["line"], shown, fix))
    else:
        results.append(finding("OPS-GHA-001", "medium", source, entry["line"], shown, fix))


def lint_text(text, source):
    entries = scan(text)
    top_keys = {entry["path"][0] for entry in entries if entry["path"]}
    if "jobs" not in top_keys and "on" not in top_keys:
        raise InputError(f"{source} has neither `on` nor `jobs`; it does not look like a workflow file")
    triggers, top_permissions, jobs = collect(entries)
    results = []

    without = [name for name, job in jobs.items() if "permissions" not in job["attrs"]]
    if top_permissions is None and without:
        results.append(finding(
            "OPS-GHA-003", "medium", source, 1,
            f"no workflow-level permissions, and job(s) {', '.join(without)} set none either",
            "Add a top-level `permissions:` block with read-only scopes (for example `contents: read`) and grant writes per job."))
    scoped = [top_permissions] if top_permissions else []
    scoped += [job["attrs"]["permissions"] for job in jobs.values() if "permissions" in job["attrs"]]
    for entry in scoped:
        if unquote(entry["value"] or "") == "write-all":
            results.append(finding(
                "OPS-GHA-004", "high", source, entry["line"], "permissions: write-all",
                "List only the scopes the job needs, each at the lowest level that works."))

    pr_target = "pull_request_target" in triggers
    pr_triggered = pr_target or "pull_request" in triggers
    head_checkout = False
    for name, job in jobs.items():
        attrs = job["attrs"]
        if "uses" in attrs:
            check_uses(attrs["uses"], source, results)
        elif "timeout-minutes" not in attrs:
            results.append(finding(
                "OPS-GHA-008", "low", source, job["line"], f"job {name} has no timeout-minutes",
                "Set timeout-minutes a little above the job's normal duration so a hung step does not burn the default limit."))
        labels = " ".join(" ".join(entry["items"]) if entry["items"] is not None else str(entry["value"] or "")
                          for entry in job["runs_on"])
        if pr_triggered and re.search(r"\bself-hosted\b", labels):
            results.append(finding(
                "OPS-GHA-010", "medium", source, job["line"],
                f"job {name} runs on a self-hosted runner in a workflow triggered by pull requests",
                "Run pull request jobs on hosted or ephemeral runners; a persistent runner keeps whatever a pull request's code leaves behind."))
        for step in job["steps"].values():
            uses = step["attrs"].get("uses")
            uses_value = unquote(uses["value"] or "") if uses else ""
            if uses:
                check_uses(uses, source, results)
            if uses and CHECKOUT.match(uses_value):
                persist = step["with"].get("persist-credentials")
                if persist is None or unquote(persist["value"] or "").lower() != "false":
                    results.append(finding(
                        "OPS-GHA-009", "low", source, uses["line"],
                        "checkout leaves the token in the local git config (persist-credentials is not false)",
                        "Add `with: persist-credentials: false` unless a later step pushes with that token."))
                for field in ("ref", "repository"):
                    target = step["with"].get(field)
                    if pr_target and target and HEAD_REF.search(target["value"] or ""):
                        head_checkout = True
                        results.append(finding(
                            "OPS-GHA-005", "high", source, target["line"],
                            "pull_request_target workflow checks out the pull request head",
                            "Do not build or run fork code with base-repository secrets. Use `pull_request` for untrusted code, or split into an unprivileged build and a privileged `workflow_run` that only reads artifacts."))
                unsafe = step["with"].get("allow-unsafe-pr-checkout")
                if pr_target and unsafe and unquote(unsafe["value"] or "").lower() == "true":
                    head_checkout = True
                    results.append(finding(
                        "OPS-GHA-005", "high", source, unsafe["line"],
                        "pull_request_target workflow opts in to checking out fork code (allow-unsafe-pr-checkout: true)",
                        "Remove the opt-in unless nothing in the job builds, installs or runs the checked-out code."))
            injectable = [step["attrs"]["run"]] if "run" in step["attrs"] else []
            if uses and GITHUB_SCRIPT.match(uses_value) and "script" in step["with"]:
                injectable.append(step["with"]["script"])
            for entry in injectable:
                for line, text in text_lines(entry):
                    if pr_target and entry["key"] == "run" and SHELL_PR_CHECKOUT.search(text):
                        head_checkout = True
                        results.append(finding(
                            "OPS-GHA-005", "high", source, line,
                            "pull_request_target workflow fetches the pull request head in a script",
                            "Do not build or run fork code with base-repository secrets; use `pull_request` for untrusted code."))
                    for expression in EXPRESSION.findall(text):
                        match = UNTRUSTED.search(expression)
                        if match:
                            results.append(finding(
                                "OPS-GHA-007", "high", source, line,
                                f"untrusted value {match.group(0)} is expanded into the script before the shell runs",
                                "Pass it through `env:` (for example TITLE: ${{ ... }}) and use \"$TITLE\" quoted in the script."))
    if pr_target and not head_checkout:
        results.append(finding(
            "OPS-GHA-006", "info", source, triggers["pull_request_target"],
            "pull_request_target runs with the base repository's token and secrets",
            "Keep it only for jobs that never run pull request code (labeling, commenting); otherwise use `pull_request`."))

    results.sort(key=lambda item: (item["_line"], item["id"]))
    for item in results:
        del item["_line"]
    return results


def build_report(findings, fail_on, extra):
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for item in findings:
        counts[item["severity"]] += 1
    failed = fail_on != "none" and any(
        SEVERITIES.index(item["severity"]) >= SEVERITIES.index(fail_on) for item in findings)
    report = {"tool": "workflow_lint"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lint GitHub Actions workflow files. Reads the files only; contacts nothing.")
    parser.add_argument("files", nargs="+", help="workflow YAML files (or - for stdin)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    findings = []
    try:
        for path in args.files:
            findings.extend(lint_text(read_text(path), path))
    except InputError as error:
        print(json.dumps({"tool": "workflow_lint", "error": str(error)}, indent=2))
        return 2
    report, failed = build_report(findings, args.fail_on, {"files": list(args.files)})
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
