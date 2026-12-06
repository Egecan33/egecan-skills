#!/usr/bin/env python3
"""Assign each logged RAG query to the first pipeline stage that failed.

Input is JSONL, one record per query:
    {"qid": "q1",
     "gold_ids": ["c3"],            chunk ids that contain the answer; [] if none exists
     "gold_in_index": true,         is the gold content in the index at all
     "retrieved_ids": ["c9", "c3"], ranked retriever output
     "context_ids": ["c9", "c3"],   what reached the prompt, in prompt order
     "answer_correct": false,
     "abstained": false}

Stages, checked in this order
    answered-without-evidence  no gold exists, yet the system answered
    missing-content            gold exists but is not in the index
    not-retrieved              gold is indexed but absent from retrieved_ids
    dropped-before-context     gold was retrieved but did not reach the prompt
    wrong-abstain              gold was in the prompt and the system abstained
    not-used                   gold was in the prompt and the answer is wrong
    ok                         everything above passed (or no gold and abstained)

"Gold is present" means any gold id by default, or every gold id with
--require-all-gold. Each record also reports the rank of the first gold id in
retrieved_ids and whether the first gold id sat in the first, middle or last
third of the context ("only" when the context holds a single chunk).

What it does not do
- It trusts the labels. Wrong gold ids or a wrong answer_correct flag give a
  wrong stage.
- It names the stage where evidence was lost, not the cause. A not-retrieved
  bucket can come from chunking, the query, the index or a filter.
- A correct answer without gold in the prompt is still reported at its failing
  stage and counted under correct_without_gold_in_context, because that
  answer was not grounded.

Exit codes: 0 success, 2 unusable input.
"""

from __future__ import annotations

import argparse
import json
import sys

STAGES = (
    "missing-content",
    "not-retrieved",
    "dropped-before-context",
    "not-used",
    "wrong-abstain",
    "answered-without-evidence",
    "ok",
)


class InputError(Exception):
    """Raised when the input cannot be triaged."""


def read_text(path: str) -> str:
    try:
        if path == "-":
            return sys.stdin.read().removeprefix("\ufeff")
        with open(path, "r", encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"{path}: not UTF-8 text") from exc


def parse_json(text: str, label: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise InputError(f"{label}: not valid JSON ({exc.msg})") from exc
    except RecursionError as exc:
        raise InputError(f"{label}: JSON is nested too deeply") from exc


def id_list(record: dict, field: str, line: int) -> list[str]:
    value = record.get(field)
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise InputError(f"line {line}: '{field}' must be a list of strings")
    return value


def flag(record: dict, field: str, line: int) -> bool:
    value = record.get(field)
    if not isinstance(value, bool):
        raise InputError(f"line {line}: '{field}' must be true or false")
    return value


def load_records(raw: str) -> list[dict]:
    records: list[dict] = []
    seen: set[str] = set()
    for number, line in enumerate(raw.split("\n"), start=1):  # not splitlines: U+2028 is legal inside JSON
        if not line.strip():
            continue
        record = parse_json(line, f"line {number}")
        if not isinstance(record, dict):
            raise InputError(f"line {number}: expected a JSON object")
        qid = record.get("qid")
        if not isinstance(qid, str) or not qid:
            raise InputError(f"line {number}: 'qid' must be a non-empty string")
        if qid in seen:
            raise InputError(f"line {number}: duplicate qid {qid!r}")
        seen.add(qid)
        gold = id_list(record, "gold_ids", number)
        records.append(
            {
                "qid": qid,
                "gold_ids": gold,
                "gold_in_index": flag(record, "gold_in_index", number) if gold else bool(record.get("gold_in_index", False)),
                "retrieved_ids": id_list(record, "retrieved_ids", number),
                "context_ids": id_list(record, "context_ids", number),
                "answer_correct": flag(record, "answer_correct", number),
                "abstained": flag(record, "abstained", number),
            }
        )
    if not records:
        raise InputError("no records found in input")
    return records


def context_third(index: int, size: int) -> str:
    """Which third of the context holds position `index` (0-based), by the item's midpoint."""
    if size == 1:
        return "only"
    midpoint = 2 * index + 1  # in half-items
    if midpoint * 3 < 2 * size:
        return "first"
    if midpoint * 3 > 4 * size:
        return "last"
    return "middle"


def present(gold: list[str], ids: list[str], require_all: bool) -> bool:
    pool = set(ids)
    hits = [item in pool for item in gold]
    return all(hits) if require_all else any(hits)


def classify(record: dict, require_all: bool = False) -> dict:
    gold = record["gold_ids"]
    retrieved = record["retrieved_ids"]
    context = record["context_ids"]
    first_rank = next((rank for rank, item in enumerate(retrieved, start=1) if item in set(gold)), None)
    first_context = next((index for index, item in enumerate(context) if item in set(gold)), None)
    in_context = bool(gold) and present(gold, context, require_all)
    in_retrieved = bool(gold) and present(gold, retrieved, require_all)
    warnings: list[str] = []

    if not gold:
        stage = "ok" if record["abstained"] else "answered-without-evidence"
    elif not record["gold_in_index"]:
        stage = "missing-content"
        if first_rank is not None or first_context is not None:
            warnings.append("gold_in_index is false but a gold id was retrieved or in context; check the labels")
    elif not in_retrieved and not in_context:
        stage = "not-retrieved"
    elif not in_context:
        stage = "dropped-before-context"
    elif record["abstained"]:
        stage = "wrong-abstain"
    elif not record["answer_correct"]:
        stage = "not-used"
    else:
        stage = "ok"

    if in_context and not in_retrieved:
        warnings.append("gold is in context_ids but not in retrieved_ids; ids may change between stages")
    if record["abstained"] and record["answer_correct"] and gold:
        warnings.append("record is both abstained and answer_correct; check the labels")

    result = {
        "qid": record["qid"],
        "stage": stage,
        "first_gold_rank": first_rank,
        "gold_context_position": None if first_context is None else first_context + 1,
        "gold_context_third": None if first_context is None else context_third(first_context, len(context)),
        "context_size": len(context),
        "correct_without_gold_in_context": bool(gold) and record["answer_correct"] and not record["abstained"] and not in_context,
    }
    if warnings:
        result["warnings"] = warnings
    return result


def triage(records: list[dict], require_all: bool = False) -> dict:
    results = [classify(record, require_all) for record in records]
    total = len(results)
    counts = {stage: 0 for stage in STAGES}
    for item in results:
        counts[item["stage"]] += 1
    failing = [stage for stage in STAGES if stage != "ok" and counts[stage] > 0]
    largest = max(failing, key=lambda stage: counts[stage]) if failing else None  # ties: earlier stage wins

    thirds = {"first": 0, "middle": 0, "last": 0, "only": 0}
    for item in results:
        if item["stage"] == "not-used" and item["gold_context_third"]:
            thirds[item["gold_context_third"]] += 1
    ranks = sorted(item["first_gold_rank"] for item in results if item["first_gold_rank"] is not None)

    return {
        "tool": "rag_triage",
        "params": {"require_all_gold": require_all},
        "summary": {
            "queries": total,
            "stages": {stage: {"count": counts[stage], "share": round(counts[stage] / total, 4)} for stage in STAGES},
            "work_first": largest,
            "work_first_reason": (
                f"{counts[largest]} of {total - counts['ok']} failures are {largest}" if largest else "no failures in this sample"
            ),
            "first_gold_rank": {
                "queries_with_gold_retrieved": len(ranks),
                "median": ranks[(len(ranks) - 1) // 2] if ranks else None,
                "worst": ranks[-1] if ranks else None,
            },
            "not_used_by_context_third": thirds,
            "correct_without_gold_in_context": sum(1 for item in results if item["correct_without_gold_in_context"]),
        },
        "queries": results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Assign each RAG query to its first failing stage. Prints JSON.")
    parser.add_argument("records", help="path to a JSONL file of per-query records, or - for stdin")
    parser.add_argument("--require-all-gold", action="store_true",
                        help="count gold as present only when every gold id is there (default: any)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        records = load_records(read_text(args.records))
    except InputError as exc:
        print(json.dumps({"tool": "rag_triage", "error": str(exc)}, indent=2))
        return 2
    print(json.dumps(triage(records, require_all=args.require_all_gold), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
