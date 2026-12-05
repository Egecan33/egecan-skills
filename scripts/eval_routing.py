#!/usr/bin/env python3
"""Measure the skill router as a retrieval system and keep the README numbers current.

The catalog is the corpus, a task description is the query, and the right skill is the
relevant document. Queries come from evals/routing/*.jsonl (written without access to the
skills or their hints) and from the evidence pack's older routing prompts in
evals/cases.json.

Queries are split in half by a hash of their id. Tune on `dev` only; the headline numbers
are the `test` half. Three things are measured:

  positives     the expected skill's rank: top-1, top-3 and MRR over the first five
  out-of-scope  no skill fits: the share the router flags as not confident
  near misses   a named skill must not be ranked first

  python3 scripts/eval_routing.py            print the report
  python3 scripts/eval_routing.py --json     print every measurement
  python3 scripts/eval_routing.py --misses   list test-split positives outside the top 3
  python3 scripts/eval_routing.py --write    rewrite the block in README.md
  python3 scripts/eval_routing.py --check    exit 1 if below evals/routing/thresholds.json
                                             or if the README block is stale
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
BLOCK = re.compile(r"(<!-- routing:start -->\n).*?(<!-- routing:end -->)", re.S)
TURKISH = set("çğıöşüÇĞİÖŞÜ")
LEGS = ("head", "body", "chars")


def load_router():
    spec = importlib.util.spec_from_file_location("route", ROOT / "skills/skill-router/scripts/route.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def split_of(qid: str) -> str:
    return "dev" if int(hashlib.sha256(qid.encode()).hexdigest(), 16) % 2 == 0 else "test"


def load_queries(root: Path = ROOT) -> list[dict]:
    rows = []
    for path in sorted((root / "evals/routing").glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                kind = "out-of-scope" if row["expect"] is None else "positive"
                rows.append({"id": row["id"], "query": row["query"], "lang": row["lang"], "kind": kind,
                             "skill": row["expect"], "source": "blind"})
    for case in json.loads((root / "evals/cases.json").read_text(encoding="utf-8"))["cases"]:
        if case["kind"] == "routing":
            rows.append({"id": case["id"], "query": case["prompt"],
                         "lang": "tr" if TURKISH & set(case["prompt"]) else "en",
                         "kind": "positive" if case["should_trigger"] else "near-miss",
                         "skill": case["skill"], "source": "legacy"})
    for row in rows:
        row["split"] = split_of(row["id"])
    return rows


def run(route, router, rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        result = router.search(row["query"], top=5)
        ranked = [c["skill"] for c in result["candidates"]]
        rank = ranked.index(row["skill"]) + 1 if row["skill"] in ranked else None
        out.append({**row, "ranked": ranked, "rank": rank, "confident": result["confident"]})
    return out


def summarize(results: list[dict]) -> dict:
    positives = [r for r in results if r["kind"] == "positive"]
    outside = [r for r in results if r["kind"] == "out-of-scope"]
    misses = [r for r in results if r["kind"] == "near-miss"]
    count = len(positives)
    summary = {"positives": count}
    if count:
        summary["top1"] = sum(r["rank"] == 1 for r in positives) / count
        summary["top3"] = sum(r["rank"] is not None and r["rank"] <= 3 for r in positives) / count
        summary["mrr"] = sum(1 / r["rank"] for r in positives if r["rank"]) / count
        summary["confident"] = sum(r["confident"] for r in positives) / count
    if outside:
        summary["out_of_scope"] = len(outside)
        summary["out_of_scope_flagged"] = sum(not r["confident"] for r in outside) / len(outside)
    if misses:
        summary["near_misses"] = len(misses)
        summary["near_miss_not_first"] = sum((r["ranked"] or [None])[0] != r["skill"] for r in misses) / len(misses)
    return summary


def evaluate(root: Path = ROOT) -> dict:
    route = load_router()
    skills = route.load(root / "skills")
    rows = load_queries(root)
    default = dict(route.WEIGHTS)
    results = run(route, route.Router(skills), rows)
    test = [r for r in results if r["split"] == "test"]
    report = {"queries": len(rows), "skills": len(skills),
              "weights": default, "rrf_k": route.RRF_K, "confident_coverage": route.CONFIDENT_COVERAGE,
              "test": summarize(test), "dev": summarize([r for r in results if r["split"] == "dev"]),
              "test_by_language": {lang: summarize([r for r in test if r["lang"] == lang]) for lang in ("en", "tr")},
              "test_by_source": {src: summarize([r for r in test if r["source"] == src]) for src in ("blind", "legacy")},
              "ablation": {}}
    for leg in LEGS:
        route.WEIGHTS = {name: float(name == leg) for name in LEGS}
        alone = run(route, route.Router(skills), rows)
        report["ablation"][leg] = {half: summarize([r for r in alone if r["split"] == half]) for half in ("dev", "test")}
    route.WEIGHTS = default
    report["ablation"]["fused"] = {"dev": report["dev"], "test": report["test"]}
    report["misses_test"] = [{"id": r["id"], "expected": r["skill"], "got": r["ranked"][:3], "query": r["query"]}
                             for r in test if r["kind"] == "positive" and (r["rank"] is None or r["rank"] > 3)]
    return report


def percent(value: float) -> str:
    return f"{round(value * 100)}%"


def table(report: dict) -> str:
    test = report["test"]
    lines = ["| Held-out queries (test half) | Queries | Right skill first | In the top 3 | MRR |",
             "| --- | ---: | ---: | ---: | ---: |"]
    for label, part in (("All", test), ("English", report["test_by_language"]["en"]),
                        ("Turkish", report["test_by_language"]["tr"])):
        lines.append(f"| {label} | {part['positives']} | {percent(part['top1'])} | {percent(part['top3'])} | "
                     f"{part['mrr']:.2f} |")
    lines += ["", "| Ranker | Dev: first | Dev: top 3 | Test: first | Test: top 3 |", "| --- | ---: | ---: | ---: | ---: |"]
    names = {"head": "BM25 over name, description and hints", "body": "BM25 over the instructions",
             "chars": "Character 4-gram similarity", "fused": "All three, reciprocal rank fusion"}
    for leg, label in names.items():
        dev, held = report["ablation"][leg]["dev"], report["ablation"][leg]["test"]
        lines.append(f"| {label} | {percent(dev['top1'])} | {percent(dev['top3'])} | "
                     f"{percent(held['top1'])} | {percent(held['top3'])} |")
    lines.append("")
    extra = [f"{round(test['confident'] * test['positives'])} of {test['positives']} in-scope queries were marked "
             "`confident: true`"]
    if "out_of_scope" in test:
        flagged = round(test["out_of_scope_flagged"] * test["out_of_scope"])
        extra.append(f"{flagged} of {test['out_of_scope']} out-of-scope queries were marked `confident: false`")
    if "near_misses" in test:
        passed = round(test["near_miss_not_first"] * test["near_misses"])
        extra.append(f"on {test['near_misses']} near-miss prompts written to resemble one skill, that skill was still "
                     f"ranked first {test['near_misses'] - passed} times, which is why the agent reads the descriptions")
    lines.append("Also on the test half: " + "; ".join(extra) + ".")
    lines.append("")
    lines.append(f"{report['queries']} queries over {report['skills']} skills, split in half by id hash. "
                 "Generated by `python3 scripts/eval_routing.py --write` and checked in CI.")
    return "\n".join(lines) + "\n"


def below_thresholds(report: dict, root: Path = ROOT) -> list[str]:
    path = root / "evals/routing/thresholds.json"
    if not path.is_file():
        return ["evals/routing/thresholds.json is missing"]
    failures = []
    for key, floor in json.loads(path.read_text(encoding="utf-8"))["test"].items():
        value = report["test"].get(key)
        if value is None or value < floor:
            failures.append(f"test {key} = {value} is below the floor {floor}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    for flag in ("--json", "--misses", "--write", "--check"):
        mode.add_argument(flag, action="store_true")
    args = parser.parse_args()
    report = evaluate()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    if args.misses:
        print(json.dumps(report["misses_test"], indent=2, ensure_ascii=False))
        return 0
    block = table(report)
    if not (args.write or args.check):
        print(block, end="")
        return 0
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    if not BLOCK.search(text):
        print("README.md has no routing:start / routing:end block", file=sys.stderr)
        return 1
    updated = BLOCK.sub(lambda m: m.group(1) + block + m.group(2), text)
    if args.write:
        readme.write_text(updated, encoding="utf-8")
        print("README.md routing table written")
        return 0
    failures = below_thresholds(report)
    if updated != text:
        failures.append("README.md routing table is stale; run: python3 scripts/eval_routing.py --write")
    for failure in failures:
        print(failure, file=sys.stderr)
    if not failures:
        print("routing eval is at or above its floors and the README table is current")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
