#!/usr/bin/env python3
"""Lint one Dockerfile for security, cache and image-size problems.

Checks
  OPS-DKR-001  base image has no tag or uses `latest`
  OPS-DKR-002  base image is not pinned by digest (info)
  OPS-DKR-003  final stage sets no USER, or ends as root
  OPS-DKR-004  ADD fetches a remote URL without --checksum
  OPS-DKR-005  ADD used where COPY would do
  OPS-DKR-006  `apt-get update` in a RUN that installs nothing
  OPS-DKR-007  apt install without --no-install-recommends
  OPS-DKR-008  apt lists not removed in the RUN that fetched them
  OPS-DKR-009  pip install without --no-cache-dir
  OPS-DKR-010  whole build context copied before the dependency install
  OPS-DKR-011  secret-looking ENV or ARG name with a literal value, given
               directly or as a `${VAR:-default}`
  OPS-DKR-012  curl or wget output piped into a shell
  OPS-DKR-013  shell-form CMD or ENTRYPOINT
  OPS-DKR-014  single-stage build that installs compilers or runs a build
               (not when the same RUN removes the packages again)
  OPS-DKR-015  no HEALTHCHECK (info; Kubernetes ignores it)
  OPS-DKR-016  sudo in a RUN

Parser: handles line continuations (and the `escape` directive), comments,
parser directives, multi-stage `FROM ... AS name`, and global ARG defaults
substituted into FROM. A `FROM <earlier stage>` is not treated as a base
image, and USER and HEALTHCHECK are inherited along such a chain. Checks
007, 008 and 009 look only at the final stage and the stages it is built
FROM, because layers of a discarded build stage do not reach the image.

Limits: heredoc bodies (`<<EOF`) are attached to their instruction as raw
text and not parsed as shell; ONBUILD instructions are skipped; a FROM that
still contains an unresolved variable is not checked; RUN commands are
matched with regular expressions, not a shell parser, so unusual quoting
can hide or fake a match. The script cannot see what the base image
contains, including a USER it may already set, and it does not read
.dockerignore or build anything. Secret values are never echoed: a
secret-named ARG substituted into FROM is shown as `***`. Which names
look like secrets is a heuristic: for check 011, names ending like a
setting (`_FILE`, `_LIFETIME`, `_PROVIDER` and similar) and on/off values
are skipped; the FROM masking has no such exemption.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import shlex
import sys

SEVERITIES = ["info", "low", "medium", "high"]
# TOKENIZER and TOKENIZATION are not tokens; a glued suffix such as SECRETKEY still names a secret.
SECRET_NAME = re.compile(
    r"PASSWORD|PASSWD|PASSPHRASE|CREDENTIAL|PRIVATE_?KEY|ACCESS_?KEY|SECRET|API_?KEY|TOKEN(?!IZ)", re.IGNORECASE)
# A name that ends like a setting describes the secret (where it is, how long it lives); it does not hold it.
NOT_A_SECRET = re.compile(
    r"_(FILE|PATH|DIR|NAME|URL|URI|ENDPOINT|TTL|EXPIRY|EXPIRES|EXPIRATION|LIFETIME|TIMEOUT|ENABLED|DISABLED|REQUIRED"
    r"|LENGTH|HEADER|ID|PROVIDER|BACKEND|TYPE|MODE|ALGORITHM|ALGO|VERSION|PREFIX|SUFFIX|COUNT|SIZE|LIMIT|INTERVAL"
    r"|SECONDS|MINUTES|HOURS|DAYS|ROTATION|POLICY|REGION|MOUNT|SOURCE|ISSUER|AUDIENCE|SCOPE|SCOPES)$", re.IGNORECASE)
SWITCH_VALUES = {"true", "false", "yes", "no", "on", "off", "none", "null"}
DEFAULTED = re.compile(r"\$\{[A-Za-z_][A-Za-z0-9_]*:?-([^}]*)\}")
DIRECTIVE = re.compile(r"^#\s*([A-Za-z]+)\s*=\s*(\S.*)$")
HEREDOC = re.compile(r"(?<!<)<<-?\s*([\"']?)([A-Za-z_][A-Za-z0-9_]*)\1")
# apt options before the subcommand; -o, -c, -t and their long forms take an argument of their own.
APT = (r"\bapt(?:-get)?\s+(?:-[oct]\s+\S+\s+|--(?:option|config-file|target-release)(?:=\S+|\s+\S+)\s+"
       r"|-\S+\s+)*")
APT_UPDATE = re.compile(APT + r"update\b")
APT_INSTALL = re.compile(APT + r"install\b")
APT_USE = re.compile(APT + r"(?:install|upgrade|dist-upgrade|full-upgrade|build-dep)\b")
PIP_INSTALL = re.compile(r"(?<!\buv )\bpip(?:3(?:\.\d+)?)?\s+(?:-\S+\s+)*install\b")  # `uv pip` is not pip
PACKAGE_REMOVAL = re.compile(
    r"\bapk\s+(?:-\S+\s+)*del\b|" + APT + r"(?:purge|remove|autoremove)\b|--auto-remove\b"
    r"|\b(?:yum|dnf|microdnf)\s+(?:-\S+\s+)*(?:remove|erase|autoremove)\b")
CACHE_MOUNT = re.compile(r"--mount=[^\s]*type=cache")
DEP_INSTALL = re.compile(
    r"\b(?:pip(?:3(?:\.\d+)?)?\s+(?:-\S+\s+)*install|poetry\s+install|pipenv\s+(?:install|sync)|uv\s+sync"
    r"|npm\s+(?:ci|install|i)\b|yarn\s+install|yarn\s+--frozen-lockfile|pnpm\s+(?:install|i)\b"
    r"|bundle\s+install|composer\s+install|go\s+mod\s+download|cargo\s+fetch|dotnet\s+restore)")
COMPILER = re.compile(
    r"\b(?:apt(?:-get)?|apk|yum|dnf|microdnf)\b[^;&|]*(?<![\w.+-])"
    r"(?:build-essential|build-base|(?:gcc|g\+\+|clang)(?:-\d+(?:\.\d+)*)?|cmake|make)(?=\s|$)")
# A command starts the line or follows ; & | ( and may carry VAR=value assignments in front.
COMMAND_START = r"(?:^|[;&|(]\s*)(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*"
RUN_FLAGS = re.compile(r"^(?:--[a-z]+(?:=\S+)?\s+)+")
BUILD_STEP = re.compile(
    COMMAND_START + r"(?:go\s+build|cargo\s+build|npm\s+run\s+build|yarn\s+(?:run\s+)?build|pnpm\s+(?:run\s+)?build"
    r"|mvn\s+[^;&|]*\b(?:package|install)\b|gradle\s+[^;&|]*\bbuild\b|\./gradlew\b|make\b|dotnet\s+publish|tsc\b)")
SHELL = r"(?:/(?:[\w.-]+/)*)?(?:ba|z|da|k)?sh(?![\w.-])"
# An option of sudo or env, with its argument when the next word is neither an option nor the shell itself.
OPTION = r"-\S+(?:\s+(?!" + SHELL + r")[^\s|;&<>=-][^\s=]*(?=\s))?"
PIPE_TO_SHELL = re.compile(
    r"\b(?:curl|wget)\b[^;&|]*\|\s*(?:sudo\s+(?:" + OPTION + r"\s+)*)?(?:(?:/usr)?/bin/)?"
    r"(?:env\s+(?:(?:" + OPTION + r"|\S+=\S*)\s+)*)?" + SHELL +
    r"|\b(?:ba|z|da|k)?sh\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)\b")
SUDO = re.compile(COMMAND_START + r"sudo\s")
ARCHIVE = re.compile(r"\.(?:tar|tar\.gz|tgz|tar\.bz2|tbz2|tar\.xz|txz|tar\.zst|tar\.Z)$", re.IGNORECASE)
VARIABLE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::?[-+][^}]*)?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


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


def quoted_spans(text):
    """Character ranges that sit inside single or double quotes."""
    spans, quote, start, index = [], None, 0, 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\" and quote == '"':
                index += 1
            elif char == quote:
                spans.append((start, index))
                quote = None
        elif char == "\\":
            index += 1
        elif char in "\"'":
            quote, start = char, index
        index += 1
    return spans


def heredocs(args):
    """Heredoc delimiters in an instruction; `<<` inside a quoted string is ordinary text."""
    spans = quoted_spans(args)
    return [match.group(2) for match in HEREDOC.finditer(args)
            if not any(start < match.start() < end for start, end in spans)]


def parse(text):
    """Return (directives, instructions). Each instruction is a dict with line, cmd and args."""
    lines = text.splitlines()
    directives, index = {}, 0
    while index < len(lines):
        match = DIRECTIVE.match(lines[index].strip())
        if not match or match.group(1).lower() in directives:
            break
        directives[match.group(1).lower()] = match.group(2).strip()
        index += 1
    escape = directives.get("escape", "\\")
    if escape not in ("\\", "`"):
        escape = "\\"
    instructions = []
    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        start = index + 1
        parts = []
        while index < len(lines):
            current = lines[index].rstrip()
            index += 1
            if parts and (not current.strip() or current.strip().startswith("#")):
                continue
            if current.endswith(escape):
                parts.append(current[:-1])
                continue
            parts.append(current)
            break
        logical = " ".join(part.strip() for part in parts).strip()
        words = logical.split(None, 1)
        if not words:
            continue
        cmd = words[0].upper()
        args = words[1] if len(words) > 1 else ""
        if cmd in ("RUN", "COPY", "ADD"):
            for delimiter in heredocs(args):
                body = []
                while index < len(lines) and lines[index].strip() != delimiter:
                    body.append(lines[index])
                    index += 1
                index += 1
                args += "\n" + "\n".join(body)
        instructions.append({"line": start, "cmd": cmd, "args": args})
    return directives, instructions


def substitute(text, values):
    def replace(match):
        name = match.group(1) or match.group(2)
        return values.get(name, match.group(0))
    return VARIABLE.sub(replace, text)


def tokens_of(args):
    """Split instruction arguments; accepts the JSON-array form too."""
    stripped = args.strip()
    if stripped.startswith("["):
        try:
            value = json.loads(stripped)
            if isinstance(value, list):
                return [str(item) for item in value]
        except (json.JSONDecodeError, RecursionError):
            pass
    try:
        return shlex.split(stripped.split("\n", 1)[0])
    except ValueError:
        return stripped.split()


def assignments(cmd, args):
    """Yield (name, value) pairs from an ENV or ARG instruction."""
    tokens = tokens_of(args)
    if not tokens:
        return []
    if cmd == "ENV" and "=" not in tokens[0]:
        return [(tokens[0], " ".join(tokens[1:]))]
    pairs = []
    for token in tokens:
        name, separator, value = token.partition("=")
        pairs.append((name, value if separator else ""))
    return pairs


def split_image(image):
    """Return (tag or None, digest pinned?)."""
    name, _, digest = image.partition("@")
    last = name.rsplit("/", 1)[-1]
    tag = last.split(":", 1)[1] if ":" in last else None
    return tag, digest.startswith("sha256:")


def is_json_array(args):
    try:
        return isinstance(json.loads(args.strip()), list)
    except (json.JSONDecodeError, RecursionError):
        return False


def looks_secret(name):
    return bool(SECRET_NAME.search(name)) and not NOT_A_SECRET.search(name)


def literal_secret(name, value):
    """True when a secret-looking name is given a literal value, directly or as a ${VAR:-default}."""
    if not looks_secret(name) or not value or value.lower() in SWITCH_VALUES:
        return False
    if value.startswith("$"):
        default = DEFAULTED.fullmatch(value)
        return bool(default and default.group(1) and "$" not in default.group(1))
    return True


def finding(check, severity, line, message, fix):
    return {"id": check, "severity": severity, "where": f"line {line}", "message": message, "fix": fix, "_line": line}


def build_stages(instructions):
    """Group instructions into stages and resolve FROM references."""
    global_args, shown_args, stages, names = {}, {}, [], {}
    for item in instructions:
        if item["cmd"] == "FROM":
            tokens = [token for token in tokens_of(item["args"]) if not token.startswith("--")]
            image = substitute(tokens[0], global_args) if tokens else ""
            shown = substitute(tokens[0], shown_args) if tokens else ""
            name = tokens[2] if len(tokens) >= 3 and tokens[1].upper() == "AS" else None
            parent = names.get(image.lower())
            if parent is None and image.isdigit() and int(image) < len(stages):
                parent = int(image)
            stage = {"line": item["line"], "image": image, "shown": shown, "parent": parent, "items": []}
            if name:
                names[name.lower()] = len(stages)
            stages.append(stage)
        elif not stages:
            if item["cmd"] == "ARG":
                for name, value in assignments("ARG", item["args"]):
                    if value:
                        global_args[name] = value
                        shown_args[name] = "***" if SECRET_NAME.search(name) else value  # no setting-suffix exemption here
            item["global"] = True
        else:
            stages[-1]["items"].append(item)
    return stages


def inherited(stages, index, cmd):
    """Last instruction of `cmd` in the stage or in the stages it is built FROM."""
    seen = set()
    while index is not None and index not in seen:
        seen.add(index)
        matches = [item for item in stages[index]["items"] if item["cmd"] == cmd]
        if matches:
            return matches[-1]
        index = stages[index]["parent"]
    return None


def lint(text):
    _, instructions = parse(text)
    stages = build_stages(instructions)
    if not stages:
        raise InputError("no FROM instruction found; this does not look like a Dockerfile")
    results = []
    final = len(stages) - 1
    chain, cursor = set(), final
    while cursor is not None and cursor not in chain:
        chain.add(cursor)
        cursor = stages[cursor]["parent"]

    for item in instructions:
        if item["cmd"] in ("ENV", "ARG"):
            for name, value in assignments(item["cmd"], item["args"]):
                if literal_secret(name, value):
                    results.append(finding(
                        "OPS-DKR-011", "high", item["line"],
                        f"{item['cmd']} {name} has a literal value (not shown) and the name looks like a secret",
                        "Remove it and rotate the value; pass build-time secrets with RUN --mount=type=secret and runtime secrets from the orchestrator."))

    for number, stage in enumerate(stages):
        image = stage["image"]
        if stage["parent"] is None and image and image.lower() != "scratch" and "$" not in image:
            tag, pinned = split_image(image)
            if not pinned and tag in (None, "latest"):
                results.append(finding(
                    "OPS-DKR-001", "medium", stage["line"],
                    f"base image {stage['shown']} uses " + ("no tag" if tag is None else "the latest tag"),
                    "Pin a specific version tag so rebuilds do not silently change the base."))
            elif not pinned:
                results.append(finding(
                    "OPS-DKR-002", "info", stage["line"], f"base image {stage['shown']} is not pinned by digest",
                    "Append @sha256:<digest> for a reproducible base, and automate digest updates so patches still arrive."))

        copied_context = None
        parent = stage["parent"]
        pip_no_cache = stages[parent].get("pip_no_cache", False) if parent is not None and parent < number else False
        stage["pip_no_cache"] = pip_no_cache
        for item in stage["items"]:
            cmd, args, line = item["cmd"], item["args"], item["line"]
            if cmd == "ENV":
                for name, value in assignments(cmd, args):
                    if name == "PIP_NO_CACHE_DIR" and value:
                        pip_no_cache = True
            if cmd in ("ADD", "COPY"):
                flags = [token for token in tokens_of(args) if token.startswith("--")]
                paths = [token for token in tokens_of(args) if not token.startswith("--")]
                sources = paths[:-1]
                from_stage = any(flag.startswith("--from") for flag in flags)
                if cmd == "ADD":
                    remote = [source for source in sources
                              if re.match(r"(?:https?|git|ssh)://", source) or source.startswith("git@")]
                    if remote and not any(flag.startswith("--checksum") for flag in flags):
                        results.append(finding(
                            "OPS-DKR-004", "medium", line, "ADD fetches a remote URL without --checksum",
                            "Add --checksum=sha256:<digest> so the build fails if the file changes, or download and verify it in a RUN."))
                    elif not remote and sources and not any(ARCHIVE.search(source) for source in sources):
                        results.append(finding(
                            "OPS-DKR-005", "low", line, "ADD copies local files that are not archives",
                            "Use COPY; keep ADD for remote artifacts and for local tar archives that should be unpacked."))
                if cmd == "COPY" and not from_stage and copied_context is None and any(
                        source in (".", "./") for source in sources):
                    copied_context = line
            stage["pip_no_cache"] = pip_no_cache
            if cmd != "RUN":
                continue
            cached = bool(CACHE_MOUNT.search(args))
            command = RUN_FLAGS.sub("", args)
            if APT_UPDATE.search(args) and not APT_USE.search(args):
                results.append(finding(
                    "OPS-DKR-006", "medium", line, "apt-get update runs in a RUN that installs nothing",
                    "Put update and install in the same RUN; a cached update layer leaves later installs on stale package lists."))
            if number in chain:
                installs = len(APT_INSTALL.findall(args))
                if installs > args.count("--no-install-recommends"):
                    results.append(finding(
                        "OPS-DKR-007", "low", line, "apt install without --no-install-recommends",
                        "Add --no-install-recommends and list the packages you actually need."))
                if APT_UPDATE.search(args) and not cached and "/var/lib/apt/lists" not in args:
                    results.append(finding(
                        "OPS-DKR-008", "low", line, "apt package lists are left in the layer",
                        "End the same RUN with rm -rf /var/lib/apt/lists/*; cleaning in a later RUN does not shrink this layer."))
                pips = len(PIP_INSTALL.findall(args))
                if pips > args.count("--no-cache-dir") and not cached and not pip_no_cache:
                    results.append(finding(
                        "OPS-DKR-009", "low", line, "pip install without --no-cache-dir",
                        "Add --no-cache-dir (or use a BuildKit cache mount) so the wheel cache is not baked into the layer."))
            if copied_context is not None and DEP_INSTALL.search(args):
                results.append(finding(
                    "OPS-DKR-010", "low", copied_context,
                    f"the whole build context is copied before the dependency install on line {line}",
                    "Copy only the dependency manifests first, install, then copy the rest, so source edits do not invalidate the dependency layer."))
                copied_context = None
            if PIPE_TO_SHELL.search(args):
                results.append(finding(
                    "OPS-DKR-012", "medium", line, "a download is piped straight into a shell",
                    "Download to a file, verify a checksum or signature, then run it; or use a pinned package."))
            if SUDO.search(command):
                results.append(finding(
                    "OPS-DKR-016", "low", line, "sudo used in a RUN",
                    "Build steps already run as the current USER; switch with USER, and use a small tool such as gosu only at runtime if needed."))

    last = stages[final]
    for item in last["items"]:
        if item["cmd"] in ("CMD", "ENTRYPOINT") and not is_json_array(item["args"]):
            results.append(finding(
                "OPS-DKR-013", "low", item["line"], f"{item['cmd']} uses the shell form",
                f"Use the JSON-array form, for example {item['cmd']} [\"app\", \"--flag\"], so the process is PID 1 and receives SIGTERM."))
    user = inherited(stages, final, "USER")
    if user is None:
        results.append(finding(
            "OPS-DKR-003", "medium", last["line"], "the final stage sets no USER",
            "Create a non-root user and switch to it with USER, unless the base image already does (this script cannot see that)."))
    elif user["args"].strip().split(":")[0] in ("root", "0"):
        results.append(finding(
            "OPS-DKR-003", "medium", user["line"], "the final stage ends as root",
            "Switch to a non-root USER after the steps that need root."))
    if inherited(stages, final, "HEALTHCHECK") is None:
        results.append(finding(
            "OPS-DKR-015", "info", last["line"], "no HEALTHCHECK in the final stage",
            "Add one if the image runs under Docker or Compose. Kubernetes ignores HEALTHCHECK and uses its own probes."))
    if len(stages) == 1:
        for item in last["items"]:
            flat = RUN_FLAGS.sub("", item["args"]).replace("\n", " ; ")
            if item["cmd"] == "RUN" and (COMPILER.search(flat) or BUILD_STEP.search(flat)):
                if COMPILER.search(flat) and PACKAGE_REMOVAL.search(flat):
                    continue  # toolchain installed, used and removed in one layer: nothing to leave behind
                results.append(finding(
                    "OPS-DKR-014", "low", item["line"], "single-stage build installs compilers or runs a build",
                    "Build in one stage and COPY --from only the artifacts into a small runtime stage."))
                break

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
    report = {"tool": "dockerfile_lint"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lint one Dockerfile. Reads the file only; builds and pulls nothing.")
    parser.add_argument("dockerfile", help="path to a Dockerfile (or - for stdin)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    try:
        findings = lint(read_text(args.dockerfile))
    except InputError as error:
        print(json.dumps({"tool": "dockerfile_lint", "error": str(error)}, indent=2))
        return 2
    report, failed = build_report(findings, args.fail_on, {"file": args.dockerfile})
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
