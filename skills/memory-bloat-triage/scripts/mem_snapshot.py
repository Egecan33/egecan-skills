#!/usr/bin/env python3
"""Find where workstation memory went from saved, read-only `ps` output.

Reads one or more process snapshots in time order, taken with
`ps -axo pid,ppid,rss,etime,tty,command` (macOS) or
`ps -eo pid,ppid,rss,etime,tty,args` (Linux), and optionally the saved output
of `vm_stat`, `sysctl vm.swapusage` or `/proc/meminfo`. It ranks processes and
application groups by resident memory, compares snapshots, and sorts what
could be stopped into three tiers.

Checks
  MEM-PROC-001  resident memory kept growing across the snapshots
  MEM-PROC-002  helper that talks to a parent over pipes, but the parent is gone
  MEM-PROC-003  developer process left behind without a terminal or a parent
  MEM-PROC-004  several copies of the same command line
  MEM-PROC-005  one process above the --big-mb line
  MEM-SYS-001   swap in heavy use (high only when little memory is available as well)
  MEM-SYS-002   little memory available to new work

Stop tiers in `stop_plan`
  auto   MEM-PROC-002 only: nothing can be using the process any more
  ask    everything else worth stopping; the owner decides
  never  system processes, databases and container or VM engines, listed only when large

What it does not do: it never runs a command, sends a signal or reads a live
process. Resident set size counts shared pages once per process, so group
totals overstate; on macOS it leaves out compressed memory, so a process can
weigh more than shown. Two snapshots show growth, not a leak; a leak needs
three or more and a workload that should be steady. Command lines are data:
values that look like credentials are masked (option values, passwords inside
URLs, Authorization tokens) and nothing in them is obeyed; the masking is a
pattern match and can miss a secret passed in an unusual form. A program
under a folder whose name has a space is found by a rule of thumb. `notes`
says when a --system file held nothing the script recognises.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
COMMAND_LIMIT = 160
COLUMNS = {"PID": "pid", "PPID": "ppid", "RSS": "rss", "ELAPSED": "etime", "TTY": "tty", "TT": "tty",
           "COMMAND": "command", "COMM": "command", "ARGS": "command", "CMD": "command"}
AUTHORIZATION = re.compile(r"(?i)authorization\s*[:=]\s*")
SECRET = re.compile(r"(?i)((?:token|secret|password|passwd|api[-_]?key|auth)[-_a-z]*[=: ]+)(?!\*\*\*)(\S+)")
URL_CREDENTIAL = re.compile(r"([a-z][a-z0-9+.-]*://[^\s/:@?#]*:)([^\s?#]+)", re.IGNORECASE)
BIN_DIRS = ("/bin", "/sbin", "/MacOS", "/libexec")
SYSTEM_PREFIXES = ("/System/", "/usr/libexec/", "/usr/sbin/", "/sbin/", "/Library/Apple/", "/lib/systemd/",
                   "/usr/lib/systemd/")
SYSTEM_NAMES = {"launchd", "kernel_task", "WindowServer", "loginwindow", "systemd", "init", "kthreadd", "dbus-daemon",
                "Finder", "Dock", "sshd", "gnome-shell", "Xorg"}
DATA_STORES = re.compile(r"(?:^|/)(postgres|postmaster|mysqld|mariadbd|mongod|redis-server|clickhouse-server|"
                         r"elasticsearch|qemu-system-\S+|com\.docker\.\S+|dockerd|containerd|Docker)(?:\s|$)")
DEV_RUNTIME = re.compile(r"(?:^|/)(node|bun|deno|[Pp]ython[0-9.]*|ruby|java|dotnet|php|cargo|go|uv|npm|npx|pnpm|yarn|"
                         r"esbuild|vite|webpack|next|tsc|jupyter[-a-z]*|uvicorn|gunicorn|celery|rails|"
                         r"chrome-headless-shell|chromedriver|geckodriver)(?:\s|$)")
PIPE_HELPER = re.compile(r"(?i)(--stdio\b|\bstdio\b|language[-_]?server|tsserver|typescript-language|pyright|"
                         r"pylsp|rust-analyzer|gopls|clangd|--remote-debugging-pipe|esbuild.*--ping)")
HELPER_SUFFIX = re.compile(r"\s+Helper(?:\s+\([^)]*\))?$")


class InputError(Exception):
    pass


def read_text(path):
    try:
        if path == "-":
            return sys.stdin.read().lstrip("\ufeff")
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            return handle.read()
    except OSError as error:
        raise InputError(f"cannot read {path}: {error}")


def seconds_of(etime):
    """[[dd-]hh:]mm:ss -> seconds; None when the field is not a duration."""
    match = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", etime or "")
    if not match:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def parse_ps(text, path):
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise InputError(f"{path} is empty")
    names = [COLUMNS.get(word.upper()) for word in lines[0].split()]
    if None in names or names[-1] != "command" or not {"pid", "ppid", "rss"} <= set(names):
        raise InputError(f"{path}: the first line must be a ps header with PID, PPID, RSS and the command last; "
                         "take it with `ps -axo pid,ppid,rss,etime,tty,command`")
    rows = []
    for line in lines[1:]:
        parts = line.split(None, len(names) - 1)
        if len(parts) < len(names):
            continue
        row = dict(zip(names, parts))
        try:
            rows.append({"pid": int(row["pid"]), "ppid": int(row["ppid"]), "rss_kb": int(row["rss"]),
                         "age_s": seconds_of(row.get("etime")), "tty": row.get("tty"),
                         "command": row["command"].strip()})
        except ValueError:
            continue
    if not rows:
        raise InputError(f"{path} has a header but no process rows")
    return rows


def mb(kilobytes):
    return round(kilobytes / 1024, 1)


def mask_url(match):
    """`scheme://user:password@host`: the password runs to the last `@` of the authority,
    or of the whole word when the password itself holds a `/`. A port and an image
    digest (`name:tag@sha256:...`) are not passwords."""
    head, rest = match.group(1), match.group(2)
    authority = rest.split("/", 1)[0]
    if "@" in authority:
        cut = authority.rindex("@")
    elif "@" in rest and not re.match(r"\d{1,5}(?:/|$)", rest):
        cut = rest.rindex("@")
    else:
        return match.group(0)
    if rest[cut + 1:].startswith("sha256:"):
        return match.group(0)
    return head + "***" + rest[cut:]


def mask_authorization(command):
    """Everything after `Authorization:` is the credential, whatever the scheme word. It ends
    at the quote that opened it; without one, at the next option or URL."""
    out, position = [], 0
    for match in AUTHORIZATION.finditer(command):
        if match.start() < position:
            continue
        end = match.end()
        before = command[match.start() - 1:match.start()]
        quote = command[end:end + 1] if command[end:end + 1] in "\"'" else (before if before and before in "\"'" else "")
        start = end + 1 if quote and command[end:end + 1] == quote else end
        if quote:
            stop = command.find(quote, start)
            stop = len(command) if stop < 0 else stop
        else:
            stop = len(command)
            for word in re.finditer(r"\S+", command[start:]):
                if word.start() and (word.group().startswith("-") or "://" in word.group()):
                    stop = start + word.start()
                    break
            stop = start + len(command[start:stop].rstrip())
        if stop <= start:
            continue
        out.append(command[position:start] + "***")
        position = stop
    return "".join(out) + command[position:]


def shown(command):
    masked = URL_CREDENTIAL.sub(mask_url, command)
    masked = mask_authorization(masked)
    masked = SECRET.sub(lambda m: m.group(1) + "***", masked)
    return masked if len(masked) <= COMMAND_LIMIT else masked[:COMMAND_LIMIT - 1] + "…"


def executable(command):
    """The program path: everything up to the first argument, allowing spaces inside app bundles."""
    if command.startswith("/"):
        match = re.match(r"(/.*?\.app/Contents/MacOS/[^/]+?)(?=\s+-|\s+/|$)", command)
        if match:
            return match.group(1)
        words = command.split(" ")
        if not words[0].rsplit("/", 1)[0].endswith(BIN_DIRS):
            # A folder name with a space, as in ".../Application Support/bin/node": extend the
            # path word by word until it ends in a known runtime that sits in a bin folder.
            # A word that starts an option or another path ends the search. Without the bin
            # folder an argument such as `data/node` would be read as the program.
            # Rule of thumb, not a parser.
            for end in range(2, min(len(words), 6) + 1):
                if not words[end - 1] or words[end - 1][0] in "-/":
                    break
                path = " ".join(words[:end])
                folder, _, name = path.rpartition("/")
                if "/" in words[end - 1] and folder.endswith(BIN_DIRS) and DEV_RUNTIME.search("/" + name + " "):
                    return path
    return command.split(" ", 1)[0]


def group_of(command):
    path = executable(command)
    bundle = re.match(r".*?/([^/]+)\.app/", path + "/")
    name = bundle.group(1) if bundle else path.rsplit("/", 1)[-1]
    return HELPER_SUFFIX.sub("", name) or name


def is_system(command):
    path = executable(command)
    return path.startswith(SYSTEM_PREFIXES) or path.rsplit("/", 1)[-1] in SYSTEM_NAMES


def no_terminal(row):
    return row["tty"] in (None, "??", "?", "-")


def growth_findings(snapshots, growth_mb, growth_pct):
    findings = []
    last = snapshots[-1]
    for row in last:
        series = []
        for snapshot in snapshots:
            same = [r for r in snapshot if r["pid"] == row["pid"] and executable(r["command"]) == executable(row["command"])]
            if not same:
                series = []
                break
            series.append(same[0]["rss_kb"])
        if len(series) < 2:
            continue
        gained = series[-1] - series[0]
        if gained < growth_mb * 1024 or series[0] <= 0 or gained / series[0] * 100 < growth_pct:
            continue
        steady = all(later >= earlier for earlier, later in zip(series, series[1:]))
        if len(series) >= 3 and steady:
            severity, verdict = "high", "grew in every snapshot; a leak candidate if its workload was steady"
        elif len(series) >= 3:
            severity, verdict = "low", "grew overall but also shrank in between, which fits caching or batch work"
        else:
            severity, verdict = "medium", "grew between two snapshots; a third one is needed to call it a leak"
        findings.append({
            "id": "MEM-PROC-001", "severity": severity, "where": f"pid {row['pid']}",
            "message": f"{group_of(row['command'])}: {' -> '.join(str(mb(v)) for v in series)} MB, {verdict}",
            "fix": "Find what it was doing, then restart it or cap it; stopping it only resets the clock on a real leak",
            "pid": row["pid"]})
    return findings


def classify(row, live_pids, orphan_hours):
    """Return (check id or None, tier or None) for one process of the last snapshot."""
    command = row["command"]
    if row["pid"] == 1 or is_system(command) or DATA_STORES.search(command):
        return None, "never"
    orphan = row["ppid"] == 1 or row["ppid"] not in live_pids
    if not orphan or not no_terminal(row):
        return None, None
    if PIPE_HELPER.search(command):
        return "MEM-PROC-002", "auto"
    old_enough = row["age_s"] is None or row["age_s"] >= orphan_hours * 3600
    if DEV_RUNTIME.search(executable(command) + " ") and old_enough:
        return "MEM-PROC-003", "ask"
    return None, None


def process_findings(rows, orphan_hours, duplicate_count, big_mb):
    findings, plan = [], []
    live = {row["pid"] for row in rows}
    for row in rows:
        check, tier = classify(row, live, orphan_hours)
        size = mb(row["rss_kb"])
        if check == "MEM-PROC-002":
            findings.append({
                "id": check, "severity": "medium", "where": f"pid {row['pid']}",
                "message": f"{group_of(row['command'])} ({size} MB) serves a parent over pipes and that parent has exited",
                "fix": "Stop it with SIGTERM after confirming the pid still runs the same command", "pid": row["pid"]})
        elif check == "MEM-PROC-003":
            hours = "" if row["age_s"] is None else f", running {round(row['age_s'] / 3600, 1)} h"
            findings.append({
                "id": check, "severity": "low", "where": f"pid {row['pid']}",
                "message": f"{group_of(row['command'])} ({size} MB) has no terminal and no parent{hours}",
                "fix": "Ask the owner; it may be a service started on purpose (launchd, systemd, nohup)", "pid": row["pid"]})
        if row["rss_kb"] >= big_mb * 1024 and tier != "never":
            findings.append({
                "id": "MEM-PROC-005", "severity": "info", "where": f"pid {row['pid']}",
                "message": f"{group_of(row['command'])} holds {size} MB, above the {big_mb} MB line",
                "fix": "Decide whether this size is expected for its job; take another snapshot before judging",
                "pid": row["pid"]})
            tier = tier or "ask"
        if tier == "never" and row["rss_kb"] < big_mb * 1024:
            continue
        if tier:
            plan.append({"pid": row["pid"], "tier": tier, "rss_mb": size, "command": shown(row["command"]),
                         "confirm": f"ps -p {row['pid']} -o pid=,command=",
                         "stop": None if tier == "never" else f"kill -TERM {row['pid']}"})
    seen = {}
    for row in rows:
        if not is_system(row["command"]) and DEV_RUNTIME.search(executable(row["command"]) + " "):
            seen.setdefault(row["command"], []).append(row)
    for command, copies in seen.items():
        if len(copies) >= duplicate_count:
            total = mb(sum(r["rss_kb"] for r in copies))
            findings.append({
                "id": "MEM-PROC-004", "severity": "medium", "where": f"pids {', '.join(str(r['pid']) for r in copies)}",
                "message": f"{len(copies)} copies of `{shown(command)}` hold {total} MB together",
                "fix": "Keep the one in use and stop the rest; find what starts a new copy without ending the old one"})
            known = {item["pid"] for item in plan}
            for row in copies:
                if row["pid"] not in known:
                    plan.append({"pid": row["pid"], "tier": "ask", "rss_mb": mb(row["rss_kb"]),
                                 "command": shown(row["command"]), "confirm": f"ps -p {row['pid']} -o pid=,command=",
                                 "stop": f"kill -TERM {row['pid']}"})
    return findings, plan


def system_findings(text, swap_pct, available_pct):
    """Accept vm_stat, `sysctl vm.swapusage` and /proc/meminfo output, in one file or several joined."""
    findings, facts = [], {}
    swap = re.search(r"total = ([\d.]+)M\s+used = ([\d.]+)M", text)
    if swap:
        facts["swap_total_mb"], facts["swap_used_mb"] = float(swap.group(1)), float(swap.group(2))
    info = {key: int(value) for key, value in re.findall(r"^(\w+):\s+(\d+) kB", text, re.M)}
    if "SwapTotal" in info:
        facts["swap_total_mb"] = mb(info["SwapTotal"])
        facts["swap_used_mb"] = mb(info["SwapTotal"] - info.get("SwapFree", 0))
    if "MemTotal" in info and "MemAvailable" in info:
        facts["total_mb"], facts["available_mb"] = mb(info["MemTotal"]), mb(info["MemAvailable"])
    page = re.search(r"page size of (\d+) bytes", text)
    pages = {key.strip(): int(value) for key, value in re.findall(r"^(Pages [\w ]+|File-backed pages|Anonymous pages):\s+(\d+)\.", text, re.M)}
    if page and pages:
        size = int(page.group(1))
        counted = sum(pages.get(k, 0) for k in ("Pages free", "Pages active", "Pages inactive", "Pages speculative",
                                                "Pages wired down", "Pages occupied by compressor"))
        easy = sum(pages.get(k, 0) for k in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"))
        facts["total_mb"] = round(counted * size / 1048576, 1)
        facts["available_mb"] = round(easy * size / 1048576, 1)
        facts["compressed_mb"] = round(pages.get("Pages occupied by compressor", 0) * size / 1048576, 1)
        facts["available_is_estimate"] = True
    low = bool(facts.get("total_mb")) and facts["available_mb"] / facts["total_mb"] * 100 < available_pct
    if facts.get("swap_total_mb") and facts["swap_used_mb"] / facts["swap_total_mb"] * 100 >= swap_pct:
        findings.append({
            "id": "MEM-SYS-001", "severity": "high" if low else "medium", "where": "swap",
            "message": f"{facts['swap_used_mb']} of {facts['swap_total_mb']} MB swap is in use"
                       + ("" if low else "; memory is available now, so this records earlier pressure"),
            "fix": "Free memory from the top of the process list; swap empties only as pages are touched or processes exit"})
    if low:
        findings.append({
            "id": "MEM-SYS-002", "severity": "medium", "where": "memory",
            "message": f"about {facts['available_mb']} of {facts['total_mb']} MB is available to new work",
            "fix": "Stop the auto tier first, then take the ask tier to the owner"})
    return findings, facts


def analyze(snapshots, system_text, options):
    rows = snapshots[-1]
    findings = growth_findings(snapshots, options.growth_mb, options.growth_pct) if len(snapshots) > 1 else []
    more, plan = process_findings(rows, options.orphan_hours, options.duplicates, options.big_mb)
    system, facts = system_findings(system_text, options.swap_pct, options.available_pct) if system_text else ([], {})
    findings += more + system
    growing = {f["pid"] for f in findings if f["id"] == "MEM-PROC-001" and f["severity"] != "low"}
    known = {item["pid"] for item in plan}
    for row in rows:
        if row["pid"] in growing and row["pid"] not in known and not is_system(row["command"]):
            plan.append({"pid": row["pid"], "tier": "ask", "rss_mb": mb(row["rss_kb"]), "command": shown(row["command"]),
                         "confirm": f"ps -p {row['pid']} -o pid=,command=", "stop": f"kill -TERM {row['pid']}"})
    plan.sort(key=lambda item: (["auto", "ask", "never"].index(item["tier"]), -item["rss_mb"]))
    findings.sort(key=lambda f: (-SEVERITIES.index(f["severity"]), f["id"], f["where"]))
    for finding in findings:
        finding.pop("pid", None)
    groups = {}
    for row in rows:
        entry = groups.setdefault(group_of(row["command"]), {"processes": 0, "rss_kb": 0})
        entry["processes"] += 1
        entry["rss_kb"] += row["rss_kb"]
    top_groups = sorted(groups.items(), key=lambda item: -item[1]["rss_kb"])[:options.top]
    top = sorted(rows, key=lambda r: -r["rss_kb"])[:options.top]
    return {
        "snapshots": len(snapshots), "processes": len(rows), "rss_total_mb": mb(sum(r["rss_kb"] for r in rows)),
        "system": facts,
        "top_groups": [{"group": name, "processes": g["processes"], "rss_mb": mb(g["rss_kb"])} for name, g in top_groups],
        "top_processes": [{"pid": r["pid"], "rss_mb": mb(r["rss_kb"]), "command": shown(r["command"])} for r in top],
        "findings": findings,
        "stop_plan": plan,
        "reclaimable_mb": {tier: round(sum(i["rss_mb"] for i in plan if i["tier"] == tier), 1) for tier in ("auto", "ask")},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Rank memory use and sort stoppable processes into tiers from saved ps output. Reads files only.")
    parser.add_argument("snapshots", nargs="+", help="ps output files in time order (- for stdin); the last one is 'now'")
    parser.add_argument("--system", action="append", default=[],
                        help="saved vm_stat, `sysctl vm.swapusage` or /proc/meminfo output (repeatable)")
    parser.add_argument("--top", type=int, default=10, help="rows in the top lists (default 10)")
    parser.add_argument("--growth-mb", type=float, default=100, help="smallest growth that counts (default 100 MB, a rule of thumb)")
    parser.add_argument("--growth-pct", type=float, default=20, help="smallest relative growth that counts (default 20)")
    parser.add_argument("--orphan-hours", type=float, default=12, help="age before a parentless developer process is reported (default 12)")
    parser.add_argument("--duplicates", type=int, default=3, help="identical command lines that count as duplicates (default 3)")
    parser.add_argument("--big-mb", type=float, default=4096, help="size that flags a single process (default 4096)")
    parser.add_argument("--swap-pct", type=float, default=50, help="swap use that is reported as heavy (default 50)")
    parser.add_argument("--available-pct", type=float, default=10, help="available memory below this is reported (default 10)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    try:
        if args.top < 1 or args.duplicates < 2:
            raise InputError("--top must be at least 1 and --duplicates at least 2")
        snapshots = [parse_ps(read_text(path), path) for path in args.snapshots]
        system_text = "\n".join(read_text(path) for path in args.system)
    except InputError as error:
        print(json.dumps({"tool": "mem_snapshot", "error": str(error)}, indent=2))
        return 2
    report = {"tool": "mem_snapshot", **analyze(snapshots, system_text, args)}
    report["notes"] = [] if not args.system or report["system"] else [
        "--system input held no vm_stat, vm.swapusage or /proc/meminfo figures; swap and available memory were not judged"]
    failed = args.fail_on != "none" and any(
        SEVERITIES.index(f["severity"]) >= SEVERITIES.index(args.fail_on) for f in report["findings"])
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
