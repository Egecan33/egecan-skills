#!/usr/bin/env python3
"""Lint a set of retrieval chunks before they are embedded or indexed.

Input is JSONL, one chunk per line:
    {"id": "c1", "text": "...", "doc_id": "d1", "position": 0, "heading": "..."}
Only "id" and "text" are required.

What it checks
- size distribution in whitespace-separated words (min, median, p90, max)
- RAG-CHUNK-001 tiny chunk (fewer than --min-words)
- RAG-CHUNK-002 oversized chunk (more than --max-words)
- RAG-CHUNK-003 chunk starts mid-sentence (first letter is lower case)
- RAG-CHUNK-004 chunk ends without terminal punctuation
- RAG-CHUNK-005 code block cut in two: an odd number of ``` lines, or, for
  chunks with doc_id and position, a chunk that starts inside a block an
  earlier chunk opened (see fence_carryover for when this is skipped)
- RAG-CHUNK-006 markdown table rows cut from their header row
- RAG-CHUNK-007 exact duplicate (hash of case-folded, whitespace-collapsed text)
- RAG-CHUNK-008 near duplicate (Jaccard over word shingles >= threshold)
- RAG-CHUNK-009 no heading or document context
- RAG-CHUNK-010 adjacent chunks of one document overlap more than
  --max-overlap-ratio of the shorter chunk
- adjacent-chunk overlap statistics for chunks that share a doc_id and carry
  a position (longest suffix of one chunk that is a prefix of the next)

What it does not check
- It counts words, not model tokens, and knows nothing about any tokenizer.
- The boundary checks are heuristics for prose and markdown. Other formats
  (HTML, PDF text, source code) will produce false positives.
- Near-duplicate detection compares every pair, so it is skipped above
  --near-dup-max-chunks.
- It cannot tell whether a chunking is good. Only a retrieval evaluation on
  labeled queries can do that.

Exit codes: 0 no finding at or above --fail-on, 1 at least one, 2 unusable input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import sys

SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3}
TERMINAL = tuple(".!?:;\"')]…”’。！？；：」』）")
FENCE = re.compile(r"^\s*(```|~~~)")
TABLE_ROW = re.compile(r"^\s*\|[^|]*\|.*$")  # a leading pipe and one more; the closing pipe is optional
TABLE_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+\S")
LIST_MARKER = re.compile(r"^\s*([-*+]|\d+[.)])\s+")


class InputError(Exception):
    """Raised when the input cannot be audited."""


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


def load_chunks(raw: str) -> list[dict]:
    chunks: list[dict] = []
    seen: set[str] = set()
    for number, line in enumerate(raw.split("\n"), start=1):  # not splitlines: U+2028 is legal inside JSON
        if not line.strip():
            continue
        record = parse_json(line, f"line {number}")
        if not isinstance(record, dict):
            raise InputError(f"line {number}: expected a JSON object")
        chunk_id = record.get("id")
        text = record.get("text")
        if not isinstance(chunk_id, str) or not chunk_id:
            raise InputError(f"line {number}: 'id' must be a non-empty string")
        if not isinstance(text, str):
            raise InputError(f"line {number}: 'text' must be a string")
        if chunk_id in seen:
            raise InputError(f"line {number}: duplicate id {chunk_id!r}")
        seen.add(chunk_id)
        position = record.get("position")
        if position is not None and (isinstance(position, bool) or not isinstance(position, (int, float))):
            raise InputError(f"line {number}: 'position' must be a number")
        chunks.append(
            {
                "id": chunk_id,
                "text": text,
                "doc_id": record.get("doc_id") if isinstance(record.get("doc_id"), str) else None,
                "position": position,
                "heading": record.get("heading") if isinstance(record.get("heading"), str) else None,
            }
        )
    if not chunks:
        raise InputError("no chunks found in input")
    return chunks


def normalize(text: str) -> str:
    return " ".join(text.casefold().split())


def percentile(sorted_values: list[int], fraction: float) -> int:
    """Nearest-rank percentile: the smallest value with at least `fraction` of the data at or below it."""
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


def shingles(words: list[str], size: int) -> frozenset:
    if len(words) < size:
        return frozenset([tuple(words)]) if words else frozenset()
    return frozenset(tuple(words[i : i + size]) for i in range(len(words) - size + 1))


def jaccard(left: frozenset, right: frozenset) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def suffix_prefix_overlap(first: list[str], second: list[str]) -> int:
    """Longest run of words that ends `first` and also starts `second`."""
    limit = min(len(first), len(second))
    for size in range(limit, 0, -1):
        if first[-size:] == second[:size]:
            return size
    return 0


def first_content_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line
    return ""


def last_content_line(text: str) -> str:
    for line in reversed(text.splitlines()):
        if line.strip():
            return line
    return ""


def starts_mid_sentence(text: str) -> bool:
    line = first_content_line(text)
    if not line or FENCE.match(line) or TABLE_ROW.match(line) or LIST_MARKER.match(line) or MD_HEADING.match(line):
        return False
    if line.startswith(("    ", "\t")):
        return False  # indented code
    stripped = line.strip().lstrip("*_>\"'([ ")
    # Inline code, a link target, an HTML tag or a template tag at the start
    # is an identifier or markup, not the middle of a sentence.
    if not stripped or stripped[0] in "`<{|$/\\.-":
        return False
    for char in stripped:
        if char.isalpha():
            return char.islower()
        if char.isdigit():
            return False
    return False


def ends_unterminated(text: str) -> bool:
    line = last_content_line(text)
    if not line:
        return False
    if FENCE.match(line) or TABLE_ROW.match(line) or MD_HEADING.match(line) or unbalanced_fences(text):
        return False  # a cut code block is reported once, as RAG-CHUNK-005
    if LIST_MARKER.match(line) or line.startswith(("    ", "\t")):
        return False  # list items and indented code rarely end with punctuation
    stripped = line.strip()
    if stripped[0] in "*_`<" and stripped[-1] in "*_`>":
        return False  # a label, a lone code span or an HTML tag on its own line
    return not stripped.rstrip("*_`").endswith(TERMINAL)


def unbalanced_fences(text: str) -> bool:
    return sum(1 for line in text.splitlines() if FENCE.match(line)) % 2 == 1


def fence_lines(text: str) -> int:
    return sum(1 for line in text.splitlines() if FENCE.match(line))


def fence_carryover(ordered: list[dict], words: dict[str, list[str]]) -> list[str]:
    """Ids of chunks that start inside a code block opened by an earlier chunk of the document.

    `ordered` holds one document's chunks by position. A chunk with an even
    number of fence lines looks balanced on its own, yet it lies inside a
    block (or closes one and opens another) when the fences before it are
    unbalanced. The check needs the chunks to tile the document, so it is
    skipped when adjacent chunks share an overlap that contains a fence line
    (it would be counted twice) or when the document's fences do not pair up
    overall.
    """
    counts = [fence_lines(chunk["text"]) for chunk in ordered]
    if sum(counts) % 2 == 1:
        return []
    for first, second in zip(ordered, ordered[1:]):
        shared = suffix_prefix_overlap(words[first["id"]], words[second["id"]])
        # One shared word is a coincidence (a closing fence followed by an opening one).
        if shared > 1 and any(word.startswith(("```", "~~~")) for word in words[second["id"]][:shared]):
            return []
    inside, found = False, []
    for chunk, count in zip(ordered, counts):
        if inside and count % 2 == 0:
            found.append(chunk["id"])
        inside ^= count % 2 == 1
    return found


def headerless_table(text: str) -> bool:
    """True when a run of table rows has no separator row directly under its first row."""
    lines = text.splitlines()
    in_fence = False
    index = 0
    while index < len(lines):
        if FENCE.match(lines[index]):
            in_fence = not in_fence
            index += 1
            continue
        if in_fence or not TABLE_ROW.match(lines[index]):
            index += 1
            continue
        end = index
        while end < len(lines) and TABLE_ROW.match(lines[end]):
            end += 1
        block = lines[index:end]
        if len(block) < 2 or not TABLE_SEPARATOR.match(block[1]):
            return True
        index = end
    return False


def finding(code: str, severity: str, where: str, message: str, fix: str) -> dict:
    return {"id": code, "severity": severity, "where": where, "message": message, "fix": fix}


def audit(
    chunks: list[dict],
    min_words: int = 20,
    max_words: int = 400,
    near_dup_threshold: float = 0.8,
    shingle_size: int = 3,
    max_overlap_ratio: float = 0.5,
    near_dup_max_chunks: int = 2000,
) -> dict:
    findings: list[dict] = []
    words = {chunk["id"]: chunk["text"].split() for chunk in chunks}
    sizes = sorted(len(tokens) for tokens in words.values())

    for chunk in chunks:
        chunk_id, text = chunk["id"], chunk["text"]
        count = len(words[chunk_id])
        if count < min_words:
            findings.append(finding(
                "RAG-CHUNK-001", "medium", chunk_id,
                f"{count} words, below --min-words {min_words}",
                "Merge with a neighbour or attach it to its parent section; fragments match queries by accident.",
            ))
        if count > max_words:
            findings.append(finding(
                "RAG-CHUNK-002", "medium", chunk_id,
                f"{count} words, above --max-words {max_words}",
                "Split on structure (headings, paragraphs) or index small child chunks that point to this parent.",
            ))
        if starts_mid_sentence(text):
            findings.append(finding(
                "RAG-CHUNK-003", "low", chunk_id,
                "starts with a lower-case letter, which usually means a sentence was cut",
                "Split on sentence or block boundaries instead of a fixed character count.",
            ))
        if ends_unterminated(text):
            findings.append(finding(
                "RAG-CHUNK-004", "low", chunk_id,
                "last line has no terminal punctuation",
                "Split on sentence or block boundaries; check that the tail was not truncated.",
            ))
        if unbalanced_fences(text):
            findings.append(finding(
                "RAG-CHUNK-005", "high", chunk_id,
                "odd number of code fence lines, so a code block is cut in two",
                "Keep fenced blocks atomic, or split them between statements and repeat the fence.",
            ))
        if headerless_table(text):
            findings.append(finding(
                "RAG-CHUNK-006", "high", chunk_id,
                "table rows without a header and separator row",
                "Keep tables atomic or repeat the header row in every chunk that carries rows.",
            ))
        has_heading = bool(chunk["heading"] and chunk["heading"].strip())
        if not has_heading and not MD_HEADING.match(first_content_line(text)):
            missing_doc = chunk["doc_id"] is None
            findings.append(finding(
                "RAG-CHUNK-009", "medium" if missing_doc else "low", chunk_id,
                "no heading" + (" and no doc_id" if missing_doc else "") + ", so the chunk carries no document context",
                "Store the heading path and document title with the chunk and prepend them before embedding and indexing.",
            ))

    by_hash: dict[str, list[str]] = {}
    for chunk in chunks:
        digest = hashlib.sha256(normalize(chunk["text"]).encode("utf-8")).hexdigest()
        by_hash.setdefault(digest, []).append(chunk["id"])
    exact_pairs: set[tuple[str, str]] = set()
    for ids in by_hash.values():
        if len(ids) > 1:
            for left in ids:
                for right in ids:
                    if left < right:
                        exact_pairs.add((left, right))
            findings.append(finding(
                "RAG-CHUNK-007", "medium", ", ".join(ids),
                f"{len(ids)} chunks have identical text after normalization",
                "Deduplicate before indexing; duplicates take several top-k slots with one piece of evidence.",
            ))

    near_dup_checked = len(chunks) <= near_dup_max_chunks
    if near_dup_checked:
        sets = {chunk["id"]: shingles([w.casefold() for w in words[chunk["id"]]], shingle_size) for chunk in chunks}
        ids = [chunk["id"] for chunk in chunks]
        for i, left in enumerate(ids):
            for right in ids[i + 1 :]:
                pair = (left, right) if left < right else (right, left)
                if pair in exact_pairs:
                    continue
                score = jaccard(sets[left], sets[right])
                if score >= near_dup_threshold:
                    findings.append(finding(
                        "RAG-CHUNK-008", "medium", f"{left}, {right}",
                        f"Jaccard {score:.3f} over {shingle_size}-word shingles, at or above {near_dup_threshold}",
                        "Keep one version, or keep both only if a metadata filter (version, locale) separates them.",
                    ))
    else:
        findings.append(finding(
            "RAG-CHUNK-008", "info", "corpus",
            f"near-duplicate check skipped: {len(chunks)} chunks exceed --near-dup-max-chunks {near_dup_max_chunks}",
            "Audit a sample, or raise --near-dup-max-chunks and accept the quadratic run time.",
        ))

    by_doc: dict[str, list[dict]] = {}
    for chunk in chunks:
        if chunk["doc_id"] is not None and chunk["position"] is not None:
            by_doc.setdefault(chunk["doc_id"], []).append(chunk)
    overlaps: list[int] = []
    for doc_id in sorted(by_doc):
        ordered = sorted(by_doc[doc_id], key=lambda item: (item["position"], item["id"]))
        for chunk_id in fence_carryover(ordered, words):
            findings.append(finding(
                "RAG-CHUNK-005", "high", chunk_id,
                "starts inside a code block that an earlier chunk of the document opened",
                "Keep fenced blocks atomic, or split them between statements and repeat the fence.",
            ))
        for first, second in zip(ordered, ordered[1:]):
            shared = suffix_prefix_overlap(words[first["id"]], words[second["id"]])
            overlaps.append(shared)
            shorter = min(len(words[first["id"]]), len(words[second["id"]]))
            if shorter and shared / shorter > max_overlap_ratio:
                findings.append(finding(
                    "RAG-CHUNK-010", "low", f"{first['id']} -> {second['id']}",
                    f"{shared} overlapping words, {shared / shorter:.0%} of the shorter chunk",
                    "Reduce the overlap; heavy overlap inflates the index and returns the same text twice.",
                ))

    counts = {level: 0 for level in ("high", "medium", "low", "info")}
    for item in findings:
        counts[item["severity"]] += 1
    findings.sort(key=lambda item: (-SEVERITY_ORDER[item["severity"]], item["id"], item["where"]))

    return {
        "tool": "chunk_audit",
        "summary": {
            "chunks": len(chunks),
            "documents": len({chunk["doc_id"] for chunk in chunks if chunk["doc_id"] is not None}),
            "words": {
                "min": sizes[0],
                "median": statistics.median(sizes),
                "p90": percentile(sizes, 0.9),
                "max": sizes[-1],
            },
            "adjacent_overlap": {
                "pairs": len(overlaps),
                "pairs_with_overlap": sum(1 for value in overlaps if value > 0),
                "median_words": statistics.median(overlaps) if overlaps else None,
                "max_words": max(overlaps) if overlaps else None,
            },
            "near_duplicates_checked": near_dup_checked,
            "findings_by_severity": counts,
        },
        "findings": findings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lint retrieval chunks (JSONL) for size, boundary, duplicate, context and overlap problems.",
    )
    parser.add_argument("chunks", help="path to a JSONL file of chunks, or - for stdin")
    parser.add_argument("--min-words", type=int, default=20, help="flag chunks with fewer words (default 20)")
    parser.add_argument("--max-words", type=int, default=400, help="flag chunks with more words (default 400)")
    parser.add_argument("--near-dup-threshold", type=float, default=0.8,
                        help="Jaccard similarity at or above which two chunks are near duplicates (default 0.8)")
    parser.add_argument("--shingle-size", type=int, default=3, help="words per shingle (default 3)")
    parser.add_argument("--max-overlap-ratio", type=float, default=0.5,
                        help="flag adjacent overlap above this share of the shorter chunk (default 0.5)")
    parser.add_argument("--near-dup-max-chunks", type=int, default=2000,
                        help="skip the pairwise near-duplicate check above this many chunks (default 2000)")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info"], default="high",
                        help="exit 1 when a finding has this severity or higher (default high)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.min_words < 0 or args.max_words < args.min_words:
            raise InputError("--max-words must be at least --min-words, and both non-negative")
        if not 0.0 < args.near_dup_threshold <= 1.0:
            raise InputError("--near-dup-threshold must be in (0, 1]")
        if args.shingle_size < 1:
            raise InputError("--shingle-size must be at least 1")
        if not (math.isfinite(args.max_overlap_ratio) and args.max_overlap_ratio >= 0):
            raise InputError("--max-overlap-ratio must be a non-negative finite number")
        chunks = load_chunks(read_text(args.chunks))
    except InputError as exc:
        print(json.dumps({"tool": "chunk_audit", "error": str(exc)}, indent=2))
        return 2
    report = audit(
        chunks,
        min_words=args.min_words,
        max_words=args.max_words,
        near_dup_threshold=args.near_dup_threshold,
        shingle_size=args.shingle_size,
        max_overlap_ratio=args.max_overlap_ratio,
        near_dup_max_chunks=args.near_dup_max_chunks,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    threshold = SEVERITY_ORDER[args.fail_on]
    return 1 if any(SEVERITY_ORDER[item["severity"]] >= threshold for item in report["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
