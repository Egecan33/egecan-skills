#!/usr/bin/env python3
"""Offline, read-only checks for this repository's skill contract.

Original repository code. No dependencies, network, subprocesses, or writes.
This is not an official Agent Skills validator or a general Markdown/YAML parser.
It enforces docs/AUTHORING.md: the two-field frontmatter profile, context budgets,
catalog membership, self-contained links, dependency-free read-only scripts,
held-out routing data, source pins and file hygiene.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit


BUDGET = {"description_words": 45, "description_chars": 320, "body_words": 600,
          "reference_words": 900, "core_words": 260}
ROUTER = "skill-router"
SOURCED_PACKS = {"rag", "ops", "web", "studio"}
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
LINK = re.compile(r"!?\[[^\]\n]*\]\(([^)\n]+)\)")
CORE = re.compile(r"<!-- essentials:start.*?<!-- essentials:end -->", re.S)
IGNORED = {"__pycache__", ".git", ".venv", "eval-runs", ".pytest_cache"}
TOP_LEVEL = {"skills", "docs", "scripts", "tests", "evals", "essentials", ".claude-plugin", ".github",
             "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "CONTRIBUTING.md", "AGENTS.md", "CLAUDE.md",
             "catalog.json", "sources.lock.json", ".gitignore"}
REQUIRED = {"README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "AGENTS.md", "catalog.json", "essentials/AGENTS.md",
            "docs/VALIDATION.md", "docs/EVALUATION.md", "docs/INSTALLATION.md", "docs/KULLANIM-TR.md",
            "docs/AUTHORING.md", "docs/DESIGN.md"}
PRIVATE = [
    ("private home path", re.compile(r"/(?:Users|home)/[A-Za-z0-9_.-]+/")),
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("GitHub credential", re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")),
    ("AWS access key", re.compile(r"AKIA[A-Z0-9]{16}")),
    ("email address", re.compile(r"\b[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
]
BANNED_IMPORTS = {"subprocess", "socket", "ssl", "urllib.request", "http.client", "http.server", "ftplib",
                  "smtplib", "telnetlib", "asyncio", "multiprocessing", "ctypes", "shutil", "tempfile",
                  "webbrowser", "pickle", "marshal", "importlib"}
BANNED_CALLS = {"eval", "exec", "compile", "__import__"}
OS_CALLS = {"system", "popen", "remove", "rename", "renames", "replace", "truncate", "kill", "fork", "putenv"}
WRITE_CALLS = {"write_text", "write_bytes", "unlink", "rmdir", "removedirs", "mkdir", "makedirs", "touch",
               "chmod", "chown", "symlink_to", "hardlink_to"}
OPEN_MODULES = {"os", "io", "gzip", "bz2", "lzma", "codecs", "tarfile", "zipfile"}


def files_under(root: Path) -> tuple[list[Path], list[str]]:
    """Never follow symlinks, including links to directories outside the package."""
    files, errors = [], []
    for directory, dirs, names in os.walk(root, followlinks=False):
        base = Path(directory)
        for name in list(dirs):
            path = base / name
            if path.is_symlink():
                errors.append(f"{path.relative_to(root)}: symlink is not publishable")
                dirs.remove(name)
            elif name in IGNORED:
                dirs.remove(name)
        for name in names:
            path = base / name
            if path.is_symlink():
                errors.append(f"{path.relative_to(root)}: symlink is not publishable")
            elif path.suffix not in {".pyc", ".pyo"} and name != ".DS_Store":
                files.append(path)
    return sorted(files), errors


def load_catalog(root: Path) -> tuple[dict, list[str]]:
    """Packs, their skills and search hints. The catalog is the single list of what ships."""
    try:
        data = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
        packs = {name: list(info["skills"]) for name, info in data["packs"].items()}
        hints = data.get("hints", {})
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return {"packs": {}, "hints": {}, "skills": set(), "pack_of": {}}, [f"cannot read catalog.json: {type(exc).__name__}"]
    errors, seen = [], {}
    for pack, names in packs.items():
        for name in names:
            if name in seen:
                errors.append(f"catalog: {name} is listed in both {seen[name]} and {pack}")
            seen[name] = pack
    if data.get("schema_version") != 1:
        errors.append("catalog: schema_version must be 1")
    for name, items in hints.items():
        if name not in seen:
            errors.append(f"catalog: hints for unknown skill {name}")
        elif not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
            errors.append(f"catalog: hints for {name} must be nonempty strings")
    for name, pack in seen.items():
        if name != ROUTER and len(hints.get(name, [])) < 6:
            errors.append(f"catalog: {name} needs at least six search hints")
    return {"packs": packs, "hints": hints, "skills": set(seen), "pack_of": seen}, errors


def split_frontmatter(text: str) -> tuple[list[str], str] | None:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        return None
    try:
        end = lines.index("---", 1)
    except ValueError:
        return None
    return lines[1:end], "\n".join(lines[end + 1:])


def check_skill(path: Path) -> list[str]:
    errors = []
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        return ["missing opening frontmatter delimiter"]
    parts = split_frontmatter(text)
    if parts is None:
        return ["missing closing frontmatter delimiter"]
    front, body = parts
    fields = {}
    for line in front:
        match = re.fullmatch(r"(name|description): ([^\s].*)", line)
        if not match:
            errors.append("frontmatter must use only plain single-line name and description")
            continue
        key, value = match.groups()
        if key in fields:
            errors.append(f"duplicate frontmatter key: {key}")
        if value[0] in "\"'[{>|*&!%@`" or ": " in value or " #" in value:
            errors.append(f"{key}: unsupported YAML syntax in this profile")
        fields[key] = value
    name, description = fields.get("name", ""), fields.get("description", "")
    if not NAME.fullmatch(name) or len(name) > 64:
        errors.append("name must be 1-64 lowercase ASCII letters/digits with single hyphens")
    if name != path.parent.name:
        errors.append("name does not match parent directory")
    if not 1 <= len(description.strip()) <= 1024:
        errors.append("description must be 1-1024 characters")
    if len(description.split()) > BUDGET["description_words"] or len(description) > BUDGET["description_chars"]:
        errors.append(f"description over budget ({BUDGET['description_words']} words, "
                      f"{BUDGET['description_chars']} characters)")
    if not body.strip():
        errors.append("empty instruction body")
    if len(body.split()) > BUDGET["body_words"]:
        errors.append(f"body over budget ({BUDGET['body_words']} words)")
    if len(lines) >= 500:
        errors.append("SKILL.md must stay below 500 lines")
    return errors


def check_links(path: Path, root: Path) -> list[str]:
    """Check inline destinations; anchors and external links are not fetched."""
    errors = []
    skills_root = (root / "skills").resolve()
    inside_skill = skills_root in path.resolve().parents and path.resolve().parent != skills_root
    for raw in LINK.findall(path.read_text(encoding="utf-8")):
        target = raw.strip().strip("<>")
        parts = urlsplit(target)
        if parts.scheme in {"https", "http", "mailto"} or not parts.path:
            continue
        if parts.scheme or parts.netloc or parts.path.startswith("/"):
            errors.append("unsupported or absolute link destination")
            continue
        resolved = (path.parent / unquote(parts.path)).resolve()
        if inside_skill:
            boundary = skills_root / path.resolve().relative_to(skills_root).parts[0]
        else:
            boundary = root.resolve()
        if not resolved.is_relative_to(boundary):
            errors.append("local link escapes its permitted package boundary")
        elif not resolved.exists():
            errors.append(f"missing relative link: {parts.path}")
    return errors


def check_script(path: Path) -> list[str]:
    """A bundled script may read and compute. It may not import third-party code, reach the
    network, start processes or write files. Static check of the syntax tree; not a sandbox."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return ["script does not parse"]
    errors = []
    if not ast.get_docstring(tree):
        errors.append("script needs a module docstring stating what it checks")
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                errors.append("relative import: a script must be a single self-contained file")
            base = node.module or ""
            modules = [base] + [f"{base}.{alias.name}" for alias in node.names]
        for module in modules:
            top = module.split(".")[0]
            if top and top != "__future__" and top not in sys.stdlib_module_names:
                errors.append(f"third-party import: {top}")
            if module in BANNED_IMPORTS or top in BANNED_IMPORTS:
                errors.append(f"import not allowed in a bundled script: {module}")
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        receiver = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else None
        if isinstance(func, ast.Name) and func.id in BANNED_CALLS:
            errors.append(f"call not allowed in a bundled script: {func.id}()")
        if isinstance(func, ast.Attribute):
            from_os = receiver == "os" and (func.attr in OS_CALLS or func.attr.startswith(("exec", "spawn")))
            if from_os or func.attr in WRITE_CALLS:
                errors.append(f"call not allowed in a bundled script: .{func.attr}()")
        is_builtin_open = isinstance(func, ast.Name) and func.id == "open"
        is_method_open = isinstance(func, ast.Attribute) and func.attr == "open"
        if is_builtin_open or is_method_open:
            position = 1 if is_builtin_open or receiver in OPEN_MODULES else 0
            mode = next((k.value for k in node.keywords if k.arg == "mode"), None)
            if mode is None and len(node.args) > position:
                mode = node.args[position]
            literal = isinstance(mode, ast.Constant) and isinstance(mode.value, str)
            if receiver == "os" or (mode is not None and not (literal and not set(mode.value) & set("wax+"))):
                errors.append("open() must use a literal read-only mode")
    return sorted(set(errors))


def has_evaluator_keys(value) -> bool:
    """Guard explicit answer-key fields, not semantic contamination in prose."""
    if isinstance(value, dict):
        return any(key in {"issues", "oracles", "answer_oracles", "_answer_oracles", "assertions", "should_trigger"}
                   or key.startswith("expected") or has_evaluator_keys(item) for key, item in value.items())
    if isinstance(value, list):
        return any(has_evaluator_keys(item) for item in value)
    return False


def check_evals(root: Path, evidence: set[str]) -> list[str]:
    """The evidence pack's evaluator manifest: routing prompts and held-out behavior tasks."""
    errors = []
    try:
        data = json.loads((root / "evals/cases.json").read_text(encoding="utf-8"))
        if data.get("schema_version") != 2 or not isinstance(data.get("cases"), list):
            return ["invalid evaluation schema/version"]
        ids, routing, behavioral = set(), {}, set()
        for case in data["cases"]:
            cid = case.get("id")
            if not isinstance(cid, str) or not cid or cid in ids:
                errors.append("evaluation IDs must be unique nonempty strings")
            ids.add(cid if isinstance(cid, str) else repr(cid))
            skill, kind = case.get("skill"), case.get("kind")
            if skill not in evidence or kind not in {"routing", "behavior"}:
                errors.append(f"{cid}: unknown skill or case kind")
            if not isinstance(case.get("prompt"), str) or not case["prompt"].strip():
                errors.append(f"{cid}: missing prompt")
            if kind == "routing":
                expected = case.get("should_trigger")
                if type(expected) is not bool:
                    errors.append(f"{cid}: should_trigger must be boolean")
                else:
                    key = (skill, expected)
                    routing[key] = routing.get(key, 0) + 1
            else:
                behavioral.add(skill)
                input_name, oracle_name = case.get("input", ""), case.get("oracle", "")
                input_path, oracle_path = (root / input_name).resolve(), (root / oracle_name).resolve()
                if (not input_name.startswith("evals/inputs/") or not oracle_name.startswith("evals/oracles/")
                        or not input_path.is_relative_to(root.resolve()) or not oracle_path.is_relative_to(root.resolve())
                        or not input_path.is_file() or not oracle_path.is_file()):
                    errors.append(f"{cid}: missing or escaping input/oracle path")
                    continue
                payload = json.loads(input_path.read_text(encoding="utf-8"))
                oracle = json.loads(oracle_path.read_text(encoding="utf-8"))["cases"][cid]
                if payload.get("skill") != skill or payload.get("case_set") != "held-out-v1":
                    errors.append(f"{cid}: wrong held-out input identity")
                if has_evaluator_keys(payload):
                    errors.append(f"{cid}: evaluator answer key leaked into model input")
                if oracle.get("input") != input_name or oracle.get("input_sha256") != hashlib.sha256(input_path.read_bytes()).hexdigest():
                    errors.append(f"{cid}: input/oracle binding mismatch")
                assertions = oracle.get("assertions")
                if not isinstance(assertions, list) or not assertions or not all(
                    isinstance(item, str) and item.strip() for item in assertions
                ):
                    errors.append(f"{cid}: missing observable assertions")
                if not oracle.get("expected_outcomes"):
                    errors.append(f"{cid}: missing evaluator-only outcomes")
        for skill in sorted(evidence):
            if not all(routing.get((skill, expected), 0) >= 2 for expected in (True, False)):
                errors.append(f"{skill}: need two positive and two negative routing cases")
            if skill not in behavioral:
                errors.append(f"{skill}: need a behavior case")
        for path in root.glob("skills/*/assets/case.json"):
            teaching = json.loads(path.read_text(encoding="utf-8"))
            # expected_rows is an explicit access contract in a worked example,
            # not a case verdict; all grading keys still belong evaluator-side.
            def grading_keys(value):
                if isinstance(value, dict):
                    return any(k in {"issues", "oracles", "answer_oracles", "_answer_oracles"} or grading_keys(v) for k, v in value.items())
                return isinstance(value, list) and any(grading_keys(v) for v in value)
            if grading_keys(teaching):
                errors.append(f"{path.parent.parent.name}: grading key leaked into installed asset")
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        errors.append(f"cannot validate evals: {type(exc).__name__}")
    return errors


def squash(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def check_routing(root: Path, catalog: dict) -> list[str]:
    """Routing queries stay held out: valid labels, enough per skill, and never pasted into
    anything the search indexes (skill text or catalog hints)."""
    errors, ids, positives = [], set(), {}
    routable = catalog["skills"] - {ROUTER}
    indexed = [squash(p.read_text(encoding="utf-8")) for p in sorted(root.glob("skills/*/SKILL.md"))]
    indexed += [squash(hint) for hints in catalog["hints"].values() for hint in hints]
    paths = sorted((root / "evals/routing").glob("*.jsonl"))
    if not paths:
        return ["evals/routing: no routing query files"]
    for path in paths:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            where = f"{path.name}:{number}"
            try:
                row = json.loads(line)
            except ValueError:
                errors.append(f"{where}: not JSON")
                continue
            qid, query, expect = row.get("id"), row.get("query"), row.get("expect")
            if not isinstance(qid, str) or not qid or qid in ids:
                errors.append(f"{where}: ids must be unique nonempty strings")
            ids.add(qid)
            if not isinstance(query, str) or len(query.split()) < 3:
                errors.append(f"{where}: query must be at least three words")
                continue
            if expect is not None and expect not in routable:
                errors.append(f"{where}: expect must be a routable skill or null")
            if row.get("lang") not in {"en", "tr"}:
                errors.append(f"{where}: lang must be en or tr")
            if expect in routable:
                positives[expect] = positives.get(expect, 0) + 1
            needle = squash(query)
            if len(needle.split()) >= 6 and any(needle in text for text in indexed):
                errors.append(f"{where}: query text appears in indexed skill text or hints")
    for skill in sorted(routable):
        if positives.get(skill, 0) < 4:
            errors.append(f"evals/routing: {skill} needs at least four positive queries")
    return errors


def check_sources(root: Path, evidence: set[str]) -> list[str]:
    errors = []
    try:
        lock = json.loads((root / "sources.lock.json").read_text(encoding="utf-8"))
        if lock.get("schema_version") != 1 or len(lock.get("sources", [])) != len(evidence):
            return ["source lock requires schema version 1 and one source per evidence skill"]
        covered, identities = set(), set()
        for source in lock["sources"]:
            repo, commit = source["repo"], source["commit"]
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repo) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                errors.append("source must use repository identity and immutable 40-character commit")
                continue
            if source["id"] in identities:
                errors.append("duplicate source identity")
            identities.add(source["id"])
            covered.add(source["skill"])
            if source["license"] not in {"MIT", "Apache-2.0", "PostgreSQL"}:
                errors.append(f"{repo}: unreviewed source license")
            prefix = f"https://github.com/{repo}/blob/{commit}/"
            if not source["license_url"].startswith(prefix):
                errors.append(f"{repo}: license link is not pinned")
            snapshot = (root / source["license_snapshot"]).resolve()
            if not snapshot.is_relative_to(root.resolve()) or not snapshot.is_file():
                errors.append(f"{repo}: missing or escaping license snapshot")
            elif "Permission" not in snapshot.read_text() and "TERMS AND CONDITIONS" not in snapshot.read_text():
                errors.append(f"{repo}: incomplete license snapshot")
            if not source["reviewed_files"]:
                errors.append(f"{repo}: no file-level review")
            for item in source["reviewed_files"]:
                if not item["url"].startswith(prefix) or not re.fullmatch(r"[0-9a-f]{40}", item["blob_sha"]):
                    errors.append(f"{repo}: unpinned file review")
                if not item["license_scope"] or item["header_override_seen"] is not False:
                    errors.append(f"{repo}: license scope needs review")
        if covered != evidence:
            errors.append("source lock must cover exactly the evidence pack")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"cannot validate sources: {type(exc).__name__}")
    return errors


def check_core(root: Path) -> list[str]:
    """The drop-in working agreement stays small, and this repository uses the same text."""
    errors = []
    try:
        core = CORE.search((root / "essentials/AGENTS.md").read_text(encoding="utf-8"))
        own = (root / "AGENTS.md").read_text(encoding="utf-8")
    except OSError:
        return ["cannot read AGENTS.md files"]
    if core is None:
        return ["essentials/AGENTS.md: missing essentials:start / essentials:end markers"]
    if len(core.group(0).split()) > BUDGET["core_words"]:
        errors.append(f"essentials/AGENTS.md: core over budget ({BUDGET['core_words']} words)")
    if core.group(0) not in own:
        errors.append("AGENTS.md: must contain the essentials core unchanged")
    return errors


def check_plugin(root: Path, catalog: dict) -> list[str]:
    """The Claude Code marketplace manifest offers exactly the catalog's packs."""
    path = root / ".claude-plugin/marketplace.json"
    if not path.is_file():
        return ["missing .claude-plugin/marketplace.json"]
    try:
        plugins = json.loads(path.read_text(encoding="utf-8"))["plugins"]
        offered = {p["name"]: sorted(Path(s).name for s in p["skills"]) for p in plugins}
    except (ValueError, KeyError, TypeError):
        return ["marketplace.json: unreadable plugin list"]
    expected = {pack: sorted(names) for pack, names in catalog["packs"].items()}
    return [] if offered == expected else ["marketplace.json: plugins and skills must match catalog.json packs"]


def validate(root: Path) -> tuple[list[str], list[Path]]:
    if not root.is_dir() or root.is_symlink():
        return ["package root must be an existing real directory"], []
    files, errors = files_under(root)
    catalog, catalog_errors = load_catalog(root)
    errors.extend(catalog_errors)
    evidence = set(catalog["packs"].get("evidence", []))
    for required in sorted(REQUIRED):
        if not (root / required).is_file():
            errors.append(f"missing required document: {required}")
    skills_root = root / "skills"
    actual = {p.parent.name for p in files if p.name == "SKILL.md" and p.parent.parent == skills_root}
    if actual != catalog["skills"]:
        errors.append(f"skill set mismatch: missing={sorted(catalog['skills'] - actual)}, "
                      f"extra={sorted(actual - catalog['skills'])}")
    for name in sorted(actual & catalog["skills"]):
        if catalog["pack_of"].get(name) in SOURCED_PACKS and not (skills_root / name / "references/sources.md").is_file():
            errors.append(f"skills/{name}: this pack requires references/sources.md")
    for path in files:
        relative = path.relative_to(root)
        rel = str(relative)
        if relative.parts[0] not in TOP_LEVEL:
            errors.append(f"{rel}: outside reviewed publishable layout")
        if path.name.startswith(".env") or path.suffix in {".pem", ".key"}:
            errors.append(f"{rel}: potentially sensitive file name")
        if any(part in {".aws", ".ssh", ".codex", ".claude", ".agents"} for part in relative.parts):
            errors.append(f"{rel}: host/private configuration is not part of this package")
        try:
            content = path.read_text(encoding="utf-8")
        except (UnicodeError, OSError):
            errors.append(f"{rel}: unreadable or binary file requires review")
            continue
        for label, pattern in PRIVATE:
            if pattern.search(content):
                errors.append(f"{rel}: possible {label}; value withheld")
        if path.name == "SKILL.md":
            errors.extend(f"{rel}: {e}" for e in check_skill(path))
            if "!`" in content or "${CLAUDE_" in content:
                errors.append(f"{rel}: host-specific execution syntax is outside the portable profile")
        in_skill = relative.parts[0] == "skills" and len(relative.parts) > 2
        if in_skill and relative.parts[2] == "references" and path.suffix == ".md":
            if len(content.split()) > BUDGET["reference_words"]:
                errors.append(f"{rel}: reference over budget ({BUDGET['reference_words']} words)")
        if in_skill and path.suffix == ".py":
            errors.extend(f"{rel}: {e}" for e in check_script(path))
        if path.suffix == ".md":
            errors.extend(f"{rel}: {e}" for e in check_links(path, root))
    errors.extend(check_evals(root, evidence))
    errors.extend(check_routing(root, catalog))
    errors.extend(check_sources(root, evidence))
    errors.extend(check_core(root))
    errors.extend(check_plugin(root, catalog))
    return errors, files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--inventory", action="store_true", help="print relative file names and SHA-256 after validation")
    args = parser.parse_args()
    errors, files = validate(args.root.absolute())
    if errors:
        print(json.dumps({"status": "failed", "errors": errors}, indent=2))
        return 1
    catalog, _ = load_catalog(args.root.absolute())
    result = {"status": "passed", "skills": len(catalog["skills"]),
              "packs": {pack: len(names) for pack, names in catalog["packs"].items()},
              "files_checked": len(files), "model_evaluations": "separate: scripts/eval_behavior.py"}
    if args.inventory:
        result["inventory"] = [{"path": str(p.relative_to(args.root.absolute())),
                                "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in files]
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
