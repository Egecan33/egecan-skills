#!/usr/bin/env python3
"""Separate flaky tests from failing ones across several JUnit XML reports.

Reads two or more runs of the same suite, ideally of the same commit, one
report file per run (or several files per run with --run). A test is the pair
classname + name, so every parametrized case is its own test. A test listed
more than once in a run, or carrying Surefire's flakyFailure, flakyError,
rerunFailure or rerunError elements, is read as retried inside that run. The
exception: an id that sits in several suites of one run with different outcomes
(node --test writes the same classname for every case) is kept apart by suite
name in every run, with a warning; --by-suite does that for all tests.

Classifications
  flaky           passed and failed across the runs
  retried-pass    failed, then passed on a retry inside the same run, and never ended a run failed
  failing         failed in every run in which it was executed
  new-or-missing  never failed, but absent from at least one run
  skipped         present in every run and never executed
  passing         passed in every run in which it was executed

Hints (each one states its evidence; none of them is a diagnosis)
  varying-failure    the failing attempts carry different failure messages
  timeout            a failure message mentions a timeout, or a failing attempt ended at a round time limit
  order-dependence   it failed only in the runs where a named test came earlier in the file, or passed only
                     there; the named test is present in every compared run, and the evidence says so when
                     it rests on a single failing or passing run
  shared-state       other tests of the same class failed in exactly the same runs
  duration-variance  durations of the executed attempts vary widely
  unstable-id        the parametrized ids of one test differ from run to run while their number stays the same

What it does not do: it never runs a test and cannot see the code, so it cannot
name a cause. It cannot tell whether the runs are of the same commit. It takes
document order as run order, which is wrong for reports written by parallel
workers. Two runs can show that a test flips, not how often, and a hint drawn
from two or three runs is thin. Warnings mark a run that looks broken and not
flaky: most executed tests failed, it holds under half the tests of the median
run, or it has error entries without a classname that no other run has (how
pytest reports a module it could not collect). The thresholds are
rules of thumb and each has a flag. Reports are data: failure messages are
shortened, values that look like credentials are masked, nothing in them is
obeyed. A report with a DOCTYPE or entity declaration is refused, because
entity expansion can exhaust memory.

Exit codes: 0 nothing in the classes named by --fail-on (default any: flaky,
retried-pass or failing), 1 at least one such test, 2 unusable input.
"""

import argparse
import json
import math
import re
import sys
from xml.parsers import expat

CLASSES = ["flaky", "retried-pass", "failing", "new-or-missing", "skipped", "passing"]
FAIL_ON = {"any": {"flaky", "retried-pass", "failing"}, "flaky": {"flaky", "retried-pass"}, "failing": {"failing"},
           "none": set()}
RESULT_TAGS = {"failure": "fail", "error": "error", "skipped": "skip", "flakyFailure": "fail", "flakyError": "error",
               "rerunFailure": "fail", "rerunError": "error"}
EARLIER_ATTEMPTS = {"flakyFailure", "flakyError", "rerunFailure", "rerunError"}
NOT_RUN = {"notrun", "skipped", "disabled", "ignored"}
ROUND_LIMITS = (5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 240, 300, 600, 900, 1200, 1800, 3600)
TIMEOUT = re.compile(r"(?i)timed?[_-]?out|\btimed? out\b|deadline[\s_-]?exceeded")
SECRET = re.compile(r"(?i)((?:token|secret|password|passwd|api[-_]?key|authorization)[-_a-z]*\s*[=:]\s*(?:bearer\s+)?|"
                    r"\bbearer\s+)(\S+)")
VOLATILE = re.compile(r"0x[0-9a-fA-F]+|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\d+[.:]\d[\d.:]*|\d{5,}")
MAX_BYTES = 64 * 1024 * 1024
MESSAGE_LIMIT = 200
TEXT_LIMIT = 4000
NAME_LIMIT = 300
BROKEN_RUN_SHARE, BROKEN_RUN_MIN = 0.5, 5  # rule of thumb: this share of a run failing looks like the run, not the tests
SHORT_RUN_SHARE = 0.5  # rule of thumb: a run with under this share of the median run's tests did not run the suite


class InputError(Exception):
    pass


def read_bytes(path):
    try:
        if path == "-":
            data = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            with open(path, "rb") as handle:
                data = handle.read(MAX_BYTES + 1)
    except OSError as error:
        raise InputError(f"cannot read {path}: {error.strerror or error}")
    if len(data) > MAX_BYTES:
        raise InputError(f"{path}: larger than {MAX_BYTES // (1024 * 1024)} MB; split the report")
    if not data.strip():
        raise InputError(f"{path}: empty")
    return data


def refuse_declarations(data, path):
    """Stop at a DOCTYPE before any parser sees the bytes. Only the prolog can hold one.

    Removing NUL bytes makes UTF-16 and UTF-32 text readable as ASCII, whatever the byte order.
    """
    text = data.replace(b"\x00", b"").decode("latin-1").lstrip("\xef\xbb\xbf\xff\xfe \t\r\n")
    position = 0
    while True:
        while position < len(text) and text[position] in " \t\r\n":
            position += 1
        closer = "?>" if text.startswith("<?", position) else "-->" if text.startswith("<!--", position) else None
        end = text.find(closer, position + 2) if closer else -1
        if end < 0:
            break
        position = end + len(closer)
    if text.startswith("<!", position):
        raise InputError(f"{path}: DOCTYPE or entity declaration refused; a test report does not need one")


def squeeze(text):
    return " ".join(str(text).split())


def shorten(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def clean(text, limit):
    """Failure text for display: one line, credential-looking values masked, shortened."""
    return shorten(SECRET.sub(lambda match: match.group(1) + "***", squeeze(text)), limit)


def base_of(name):
    """test_x[case] -> test_x; None when the name carries no parameter id."""
    return name[:name.find("[")] if name.endswith("]") and name.find("[") > 0 else None


def seconds_of(value):
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def attempts_of(case):
    """One <testcase> element -> its attempts in order; Surefire's rerun elements are earlier attempts."""
    def attempt(outcome, result, time):
        if result is None:
            return {"outcome": outcome, "time": time, "message": "", "timeout": False}
        text = "".join(result["text"])
        first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
        kind, message = result["attrs"].get("type", ""), result["attrs"].get("message", "") or first_line
        shown = f"{kind}: {message}" if kind and message and kind not in message else message or kind
        return {"outcome": outcome, "time": time, "message": clean(shown, MESSAGE_LIMIT),
                "timeout": bool(TIMEOUT.search(f"{kind} {message} {text}"))}

    results, attrs = case["results"], case["attrs"]
    attempts = [attempt(RESULT_TAGS[r["tag"]], r, seconds_of(r["attrs"].get("time")))
                for r in results if r["tag"] in EARLIER_ATTEMPTS]
    time = seconds_of(attrs.get("time"))
    final = next((r for tag in ("failure", "error", "skipped") for r in results if r["tag"] == tag), None)
    if final is not None:
        attempts.append(attempt(RESULT_TAGS[final["tag"]], final, time))
    elif str(attrs.get("status", "")).lower() in NOT_RUN or str(attrs.get("result", "")).lower() in NOT_RUN:
        attempts.append(attempt("skip", None, time))
    else:
        attempts.append(attempt("pass", None, time))
    return attempts


def parse_report(data, path):
    """One report file -> {"cases": [...], "timestamp": str or None, "unnamed": int}."""
    refuse_declarations(data, path)
    cases, suites = [], []
    state = {"depth": 0, "root": None, "case": None, "result": None, "timestamp": None, "unnamed": 0}

    def refuse(*_):
        raise InputError(f"{path}: DOCTYPE or entity declaration refused; a test report does not need one")

    def start(tag, attrs):
        tag = tag.rpartition(":")[2]
        state["depth"] += 1
        if state["root"] is None:
            state["root"] = tag
            if tag not in ("testsuites", "testsuite"):
                raise InputError(f"{path}: root element is <{shorten(squeeze(tag), 40)}>, not <testsuites> or <testsuite>")
        case = state["case"]
        if case is None and tag == "testsuite":
            suites.append((state["depth"], squeeze(attrs.get("name", ""))))
            if state["timestamp"] is None and attrs.get("timestamp"):
                state["timestamp"] = shorten(squeeze(attrs["timestamp"]), 40)
        elif case is None and tag == "testcase":
            state["case"] = {"depth": state["depth"], "attrs": attrs, "results": []}
        elif case is not None and state["depth"] == case["depth"] + 1 and tag in RESULT_TAGS:
            state["result"] = {"tag": tag, "attrs": attrs, "text": [], "size": 0}
            case["results"].append(state["result"])

    def end(_tag):
        case = state["case"]
        if case is not None and state["depth"] == case["depth"] + 1:
            state["result"] = None
        elif case is not None and state["depth"] == case["depth"]:
            suite = next((name for _, name in reversed(suites) if name), "")
            name = squeeze(case["attrs"].get("name", ""))
            if name:
                classname = squeeze(case["attrs"].get("classname", ""))
                cases.append({"classname": classname or suite, "bare": not classname,
                              "name": name, "suite": suite, "attempts": attempts_of(case)})
            else:
                state["unnamed"] += 1
            state["case"] = None
        if suites and suites[-1][0] == state["depth"]:
            suites.pop()
        state["depth"] -= 1

    def characters(chunk):
        result = state["result"]
        if result is not None and result["size"] < TEXT_LIMIT:
            result["text"].append(chunk)
            result["size"] += len(chunk)

    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = refuse
    parser.EntityDeclHandler = refuse
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = characters
    try:
        parser.Parse(data.lstrip(b" \t\r\n"), True)
    except (expat.ExpatError, ValueError, LookupError) as error:
        raise InputError(f"{path}: not well-formed XML ({error})")
    return {"cases": cases, "timestamp": state["timestamp"], "unnamed": state["unnamed"]}


def split_ids(reports):
    """Ids that one run holds in several suites with different outcomes: different tests, not retries."""
    seen = {}
    for report in reports:
        for case in report["cases"]:
            seen.setdefault((case["classname"], case["name"]), {}).setdefault(case["suite"], []).extend(case["attempts"])
    return {key for key, suites in seen.items()
            if len(suites) > 1 and len({run_state(attempts) for attempts in suites.values()}) > 1}


def build_runs(parsed, groups, by_suite):
    """Parsed files grouped per run -> runs. An id split by suite in one run is split in every run."""
    apart = set() if by_suite else set().union(*(split_ids(reports) for reports in parsed))
    runs = [build_run(reports, paths, by_suite, apart) for reports, paths in zip(parsed, groups)]
    for run in runs:
        run["apart"] = apart
    return runs


def build_run(reports, paths, by_suite, apart=frozenset()):
    """Several parsed files -> one run: attempts per test, first-seen order, and duplicate bookkeeping."""
    run = {"files": list(paths), "attempts": {}, "order": [], "position": {}, "suites": {}, "entries": 0,
           "bare_errors": set(), "apart": set(),
           "timestamp": next((r["timestamp"] for r in reports if r["timestamp"]), None),
           "unnamed": sum(r["unnamed"] for r in reports)}
    for report in reports:
        for case in report["cases"]:
            key = (case["classname"], case["name"])
            if by_suite or key in apart:
                key = (case["suite"],) + key
            if case["bare"] and case["attempts"][-1]["outcome"] == "error":
                run["bare_errors"].add(key)
            if key not in run["attempts"]:
                run["attempts"][key] = []
                run["position"][key] = len(run["order"])
                run["order"].append(key)
            run["attempts"][key].extend(case["attempts"])
            run["suites"].setdefault(key, set()).add(case["suite"])
            run["entries"] += 1
    return run


def label(key):
    """Test id for display. Identity is the full key; only the shown text is shortened."""
    parts = [part for part in key if part]
    if len(key) == 3 and key[0] == key[1]:
        parts = parts[1:]
    return shorten("::".join(parts), NAME_LIMIT)


def run_state(attempts):
    """Attempts of one test in one run -> absent, skip, pass, fail, retried (fail then pass) or mixed."""
    if attempts is None:
        return "absent"
    executed = [a["outcome"] == "pass" for a in attempts if a["outcome"] != "skip"]
    if not executed:
        return "skip"
    if all(executed):
        return "pass"
    if not any(executed):
        return "fail"
    return "retried" if executed[-1] else "mixed"


def numbers(indexes):
    """[0, 2] -> "runs 1 and 3"."""
    shown = [str(index + 1) for index in indexes]
    return ("run " if len(shown) == 1 else "runs ") + " and ".join(filter(None, [", ".join(shown[:-1]), shown[-1]]))


def names(keys, limit=5):
    keys = sorted(keys)
    return ", ".join(label(key) for key in keys[:limit]) + (f" and {len(keys) - limit} more" if len(keys) > limit else "")


def hint(name, consistent_with, evidence, confirm):
    return {"hint": name, "consistent_with": consistent_with, "evidence": evidence, "confirm": confirm}


def message_hint(bad):
    seen = {}
    for attempt in bad:
        if attempt["message"]:
            seen.setdefault(VOLATILE.sub("N", attempt["message"]).lower(), attempt["message"])
    if len(seen) < 2:
        return None
    shown = " | ".join(clean(message, 90) for message in list(seen.values())[:3])
    return hint("varying-failure", "a race or a nondeterministic input reaching different failure points",
                f"{len(seen)} different failure messages in {len(bad)} failing attempts: {shown}",
                "compare the stack traces of the failing attempts; one assertion with changing values points at data, "
                "different places point at timing")


def timeout_hint(bad, passing_times, slack):
    worded = sum(1 for attempt in bad if attempt["timeout"])
    slowest_pass = max(passing_times, default=None)
    at_limit = []
    for attempt in bad:
        time = attempt["time"]
        limit = next((limit for limit in ROUND_LIMITS if limit - 0.1 <= (time or 0) <= limit + max(0.5, slack * limit)), None)
        if limit is not None and (slowest_pass is None or slowest_pass < time):
            at_limit.append(f"{time:g} s near a {limit} s limit")
    if not worded and not at_limit:
        return None
    evidence = []
    if worded:
        evidence.append(f"{worded} of {len(bad)} failing attempts mention a timeout")
    if at_limit:
        evidence.append(f"{len(at_limit)} of {len(bad)} failing attempts ended at a round duration ({', '.join(at_limit[:3])})")
    if slowest_pass is not None:
        evidence.append(f"the slowest passing attempt took {slowest_pass:g} s")
    return hint("timeout", "a wait on something asynchronous or slow that sometimes does not finish inside the limit",
                "; ".join(evidence),
                "repeat the test alone under CPU load; look for a fixed sleep or a wait with a deadline, and wait on "
                "the condition instead of raising the limit")


def variance_hint(times, cv_floor, spread_floor):
    if len(times) < 3:
        return None
    mean = sum(times) / len(times)
    deviation = math.sqrt(sum((time - mean) ** 2 for time in times) / len(times))
    if mean <= 0 or deviation / mean < cv_floor or max(times) - min(times) < spread_floor:
        return None
    ordered = sorted(times)
    return hint("duration-variance", "dependence on timing, machine load or an external resource",
                f"{len(times)} timed attempts ran from {ordered[0]:g} s to {ordered[-1]:g} s, median "
                f"{ordered[len(ordered) // 2]:g} s (coefficient of variation {deviation / mean:.2f})",
                "time the test alone several times, then under load; a stable time alone points at contention")


def order_hint(key, states, runs, limit):
    failed = [index for index, state in enumerate(states) if state == "fail"]
    passed = [index for index, state in enumerate(states) if state == "pass"]
    if not failed or not passed:
        return None

    # A test missing from a run did not "run later" there, so only tests present in every compared run can be named.
    present = set.intersection(*(set(runs[index]["attempts"]) for index in failed + passed))

    def ran_before(index):
        run = runs[index]
        return {other for other in run["order"][:run["position"][key]]
                if other in present and any(attempt["outcome"] != "skip" for attempt in run["attempts"][other])}

    before = {index: ran_before(index) for index in failed + passed}
    polluters = set.intersection(*(before[i] for i in failed)) - set.union(*(before[i] for i in passed))
    setters = set.intersection(*(before[i] for i in passed)) - set.union(*(before[i] for i in failed))
    evidence = []
    if 0 < len(polluters) <= limit:
        evidence.append(f"failed in {numbers(failed)}, where {names(polluters)} ran earlier in the file, and "
                        f"passed in {numbers(passed)}, where it did not")
    if 0 < len(setters) <= limit:
        evidence.append(f"passed in {numbers(passed)}, where {names(setters)} ran earlier in the file, and "
                        f"failed in {numbers(failed)}, where it did not")
    if not evidence:
        return None
    thin = [text for count, text in ((len(failed), "one failing run"), (len(passed), "one passing run")) if count == 1]
    return hint("order-dependence", "state left behind, or set up, by another test",
                "; ".join(evidence) + " (document order taken as run order)"
                + (f"; this rests on {' and '.join(thin)}, so it may be coincidence" if thin else ""),
                "run the test alone, then directly after each named test, in both orders")


def analyze(runs, options):
    apart = set().union(*(run.get("apart", ()) for run in runs))
    keys = sorted({key for run in runs for key in run["attempts"]})
    records = []
    for key in keys:
        per_run = [run["attempts"].get(key) for run in runs]
        states = [run_state(attempts) for attempts in per_run]
        flat = [attempt for attempts in per_run if attempts for attempt in attempts]
        executed = [attempt for attempt in flat if attempt["outcome"] != "skip"]
        bad = [attempt for attempt in executed if attempt["outcome"] != "pass"]
        passed = len(executed) - len(bad)
        if passed and bad:
            classification = "flaky" if {"fail", "mixed"} & set(states) else "retried-pass"
        elif bad:
            classification = "failing"
        elif "absent" in states:
            classification = "new-or-missing"
        else:
            classification = "passing" if executed else "skipped"
        sequence = [attempt["outcome"] == "pass" for attempt in executed]
        times = [attempt["time"] for attempt in executed if attempt["time"] is not None]
        records.append({
            "key": key, "states": states, "bad": bad, "times": times, "classification": classification,
            "failed_runs": frozenset(i for i, attempts in enumerate(per_run)
                                     if attempts and any(a["outcome"] in ("fail", "error") for a in attempts)),
            "passing_times": [a["time"] for a in executed if a["outcome"] == "pass" and a["time"] is not None],
            "out": {
                "id": label(key), "classname": shorten(key[-2], NAME_LIMIT), "name": shorten(key[-1], NAME_LIMIT),
                "classification": classification,
                "runs_seen": sum(1 for state in states if state != "absent"),
                "absent_runs": [index + 1 for index, state in enumerate(states) if state == "absent"],
                "passed": passed, "failed": sum(1 for a in bad if a["outcome"] == "fail"),
                "errors": sum(1 for a in bad if a["outcome"] == "error"), "skipped": len(flat) - len(executed),
                "flips": sum(1 for left, right in zip(sequence, sequence[1:]) if left != right),
                "fail_rate": round(len(bad) / len(executed), 2) if executed else None,
                "outcomes": ["absent" if attempts is None else ">".join(a["outcome"] for a in attempts)
                             for attempts in per_run],
                "duration_s": {"min": min(times), "median": sorted(times)[len(times) // 2], "max": max(times)} if times else None,
                "messages": list(dict.fromkeys(a["message"] for a in bad if a["message"]))[:3],
                "hints": [], "notes": [],
            },
        })

    clusters, families = {}, {}
    for record in records:
        key = record["key"]
        if record["classification"] in ("flaky", "retried-pass") and key[-2]:
            clusters.setdefault((key[:-1], record["failed_runs"]), []).append(key)
        if base_of(key[-1]):
            family = families.setdefault((key[:-1], base_of(key[-1])), [set() for _ in runs])
            for index, state in enumerate(record["states"]):
                if state != "absent":
                    family[index].add(key[-1])

    for record in records:
        key, out, kind = record["key"], record["out"], record["classification"]
        hints = []
        if kind in ("flaky", "retried-pass", "failing"):
            hints.append(message_hint(record["bad"]))
            hints.append(timeout_hint(record["bad"], record["passing_times"], options.timeout_slack))
        if kind == "flaky":
            hints.append(order_hint(key, record["states"], runs, options.order_candidates))
        mates = [other for other in clusters.get((key[:-1], record["failed_runs"]), []) if other != key]
        if kind in ("flaky", "retried-pass") and len(mates) + 1 >= options.group_min:
            clean_runs = [index for index, state in enumerate(record["states"]) if state == "pass"]
            hints.append(hint(
                "shared-state", "a fixture, setup step or external resource that the class shares",
                f"failed in {numbers(sorted(record['failed_runs']))} together with {len(mates)} other "
                f"test{'s' if len(mates) != 1 else ''} of {shorten(key[-2], 120)} ({', '.join(shorten(mate[-1], 80) for mate in mates[:3])}{' and more' if len(mates) > 3 else ''})"
                + (f"; passed in {numbers(clean_runs)}" if clean_runs else ""),
                "run the class alone, repeated and in shuffled order; read its class-level setup and teardown"))
        hints.append(variance_hint(record["times"], options.cv, options.min_spread))
        family = families.get((key[:-1], base_of(key[-1])))
        if kind == "new-or-missing" and family and min(len(ids) for ids in family) > 0 \
                and len({len(ids) for ids in family}) == 1 and len(set.union(*family)) > len(family[0]):
            hints.append(hint(
                "unstable-id", "parameter ids built from values that change per run, such as addresses, times or random data",
                f"every run has {len(family[0])} case{'s' if len(family[0]) != 1 else ''} of "
                f"{shorten(base_of(key[-1]), 80)}[...] but {len(set.union(*family))} different ids across {len(runs)} runs",
                "give the parameters explicit, stable ids; until then the cases cannot be compared across runs"))
        out["hints"] = [item for item in hints if item]
        ran = sum(1 for state in record["states"] if state not in ("absent", "skip"))
        if kind == "failing" and ran < 2:
            out["notes"].append("executed in only one run; one failure cannot tell failing from flaky")
        if len(key) == 3 and (key[1], key[2]) in apart:
            out["notes"].append("the same id sits in several suites of a run with different outcomes; kept apart by suite name")
        if kind == "flaky" and out["absent_runs"]:
            out["notes"].append("absent from some runs; check that those runs completed")

    records.sort(key=lambda r: (CLASSES.index(r["classification"]), -r["out"]["flips"],
                                -(r["out"]["failed"] + r["out"]["errors"]), r["key"]))
    counts = {name: sum(1 for r in records if r["classification"] == name) for name in CLASSES}
    listed = CLASSES if options.all else CLASSES[:4]
    tests = [r["out"] for r in records if r["classification"] in listed]
    for rank, test in enumerate(tests, start=1):
        test["rank"] = rank

    warnings = []
    unnamed = sum(run["unnamed"] for run in runs)
    if unnamed:
        warnings.append(f"{unnamed} testcase elements without a name were ignored")
    split = sum(1 for run in runs for key in run["suites"] if len(run["suites"][key]) > 1)
    if split:
        warnings.append(f"{split} test ids appear in more than one suite of a run and were read as retries; "
                        "pass --by-suite if the suites are different configurations")
    if apart:
        warnings.append(f"test ids in more than one suite of a run with different outcomes: {len(apart)}; they were kept "
                        "apart by suite name, and --by-suite does that for every test")
    sizes = sorted(len(run["attempts"]) for run in runs)
    median = sizes[len(sizes) // 2]
    run_rows = []
    for index, run in enumerate(runs, start=1):
        states = [run_state(attempts) for attempts in run["attempts"].values()]
        failed, skipped = sum(1 for state in states if state in ("fail", "mixed")), states.count("skip")
        run_rows.append({"run": index, "files": run["files"], "timestamp": run["timestamp"], "tests": len(states),
                         "testcase_entries": run["entries"], "failed": failed, "retried": states.count("retried"),
                         "skipped": skipped})
        if failed >= BROKEN_RUN_MIN and failed >= BROKEN_RUN_SHARE * (len(states) - skipped):
            warnings.append(f"run {index}: {failed} of {len(states) - skipped} executed tests failed, which is consistent "
                            "with a broken run (build, environment, a service that was down); read its failures with care")
        if len(states) < SHORT_RUN_SHARE * median:
            warnings.append(f"run {index}: {len(states)} tests where the median run has {median}, which is consistent with a "
                            "run that did not finish or could not collect its tests; tests missing from it were not executed")
        elsewhere = set().union(*(other["attempts"] for other in runs if other is not run))
        lone = len(run["bare_errors"] - elsewhere)
        if lone:
            warnings.append(f"run {index}: {lone} error entr{'ies' if lone != 1 else 'y'} without a classname that no other run "
                            "has, which is consistent with modules that failed to import or collect; their tests did not run")
    return {
        "runs": run_rows,
        "summary": {"tests": len(records), **counts},
        "tests": tests,
        "warnings": warnings,
    }


def emit(document):
    """Print JSON as UTF-8 text, or as ASCII escapes when stdout cannot encode it."""
    text = json.dumps(document, indent=2, ensure_ascii=False)
    try:
        text.encode(sys.stdout.encoding or "utf-8")
    except (UnicodeError, LookupError):
        text = json.dumps(document, indent=2, ensure_ascii=True)
    print(text)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Classify tests as flaky, retried-pass, failing, new-or-missing, skipped or passing from two or "
                    "more JUnit XML reports of the same suite, with evidence-based hints. Reads files only.")
    parser.add_argument("reports", nargs="*", help="JUnit XML files in run order, one file per run (- for stdin, once)")
    parser.add_argument("--run", nargs="+", action="append", default=[], metavar="FILE",
                        help="one run made of several files (repeatable); these runs follow the positional ones")
    parser.add_argument("--fail-on", choices=sorted(FAIL_ON), default="any",
                        help="classes that make the exit code 1: any (flaky, retried-pass or failing; default), "
                             "flaky (flaky or retried-pass), failing, none")
    parser.add_argument("--all", action="store_true", help="list skipped and passing tests as well")
    parser.add_argument("--by-suite", action="store_true",
                        help="make the enclosing suite name part of every test id, for one suite run in several configurations "
                             "(ids with different outcomes in two suites of a run are kept apart without it)")
    parser.add_argument("--group-min", type=int, default=2,
                        help="tests of one class that must fail in the same runs for shared-state (default 2, a rule of thumb)")
    parser.add_argument("--order-candidates", type=int, default=5,
                        help="most tests an order-dependence hint may name; above it the evidence is too thin (default 5)")
    parser.add_argument("--cv", type=float, default=1.0,
                        help="coefficient of variation of durations that counts as high (default 1.0, a rule of thumb)")
    parser.add_argument("--min-spread", type=float, default=1.0,
                        help="smallest gap in seconds between fastest and slowest attempt for duration-variance (default 1.0)")
    parser.add_argument("--timeout-slack", type=float, default=0.03,
                        help="how far past a round limit a duration may end, as a fraction of the limit (default 0.03)")
    args = parser.parse_args(argv)
    try:
        if args.group_min < 2 or args.order_candidates < 1:
            raise InputError("--group-min must be at least 2 and --order-candidates at least 1")
        if not (math.isfinite(args.cv) and args.cv > 0 and math.isfinite(args.min_spread) and args.min_spread >= 0
                and math.isfinite(args.timeout_slack) and args.timeout_slack >= 0):
            raise InputError("--cv must be above 0; --min-spread and --timeout-slack must not be negative")
        groups = [[path] for path in args.reports] + args.run
        if len(groups) < 2:
            raise InputError("need at least two runs to tell flaky from failing; give two or more report files")
        if sum(group.count("-") for group in groups) > 1:
            raise InputError("stdin (-) can be read only once")
        raw = [[read_bytes(path) for path in group] for group in groups]
        runs = build_runs([[parse_report(data, path) for data, path in zip(blobs, group)]
                           for blobs, group in zip(raw, groups)], groups, args.by_suite)
        for index, run in enumerate(runs, start=1):
            if not run["attempts"]:
                raise InputError(f"run {index} ({', '.join(run['files'])}) has no named test cases")
    except InputError as error:
        emit({"tool": "flaky_report", "error": str(error)})
        return 2
    report = {"tool": "flaky_report", **analyze(runs, args)}
    same = [f"{left + 1} and {right + 1}" for left in range(len(raw)) for right in range(left + 1, len(raw))
            if raw[left] == raw[right]]
    if same:
        more = f" and {len(same) - 5} more pairs" if len(same) > 5 else ""
        report["warnings"].append(f"runs {'; '.join(same[:5])}{more} are byte-identical; the same report twice is one run")
    report["summary"]["failed"] = any(report["summary"][name] for name in FAIL_ON[args.fail_on])
    emit(report)
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
