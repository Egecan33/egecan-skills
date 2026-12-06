#!/usr/bin/env python3
"""Mechanical check of a cited answer against the context it was given.

Inputs
    --answer   {"abstained": false,
                "claims": [{"text": "...",
                            "citations": [{"chunk_id": "c1", "quote": "exact span"}]}]}
    --context  {"chunks": [{"id": "c1", "text": "..."}]}

What it checks
- RAG-CITE-001 high    citation names a chunk that is not in the context
- RAG-CITE-002 high    quote is missing, or is not found in the cited chunk after
                       collapsing whitespace, folding case and replacing
                       typographic quotes, dashes and spaces with plain ones
- RAG-CITE-003 high    claim has no citation
- RAG-CITE-004 medium  a number in the claim appears in none of its cited chunks
- RAG-CITE-005 low     quote shorter than three words
- RAG-CITE-006 info    context chunk that no claim cites
- RAG-CITE-007 high    abstention flag and claims disagree (abstained with
                       claims, or no claims without abstaining)
An answer with "abstained": true and no claims passes.

What it does not check
- A verbatim quote proves the words exist in the chunk. It does not prove that
  they support the claim. Entailment needs a separate review.
- It does not know whether abstaining was the right call, or whether the
  context was the right context.
- The number check is literal: digits only (full-width digits folded to
  ASCII), thousands separators removed. It
  misses numbers written as words and flags numbers that were correctly
  computed from cited figures.

Exit codes: 0 no finding at or above --fail-on, 1 at least one, 2 unusable input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata

SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3}
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
MIN_QUOTE_WORDS = 3


class InputError(Exception):
    """Raised when the input cannot be checked."""


def read_json(path: str):
    name = os.path.basename(path)
    try:
        if path == "-":
            raw = sys.stdin.read()
        else:
            with open(path, "r", encoding="utf-8-sig") as handle:
                raw = handle.read()
    except OSError as exc:
        raise InputError(f"cannot read {name}: {exc.strerror}") from exc
    except UnicodeDecodeError as exc:
        raise InputError(f"{name}: not UTF-8 text") from exc
    raw = raw.removeprefix("\ufeff")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"{name}: not valid JSON ({exc.msg})") from exc
    except RecursionError as exc:
        raise InputError(f"{name}: JSON is nested too deeply") from exc


TYPOGRAPHY = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u2032": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u00ad": None, "\u200b": None, "\u200c": None, "\u200d": None, "\ufeff": None,
})


def normalize(text: str) -> str:
    """Fold what a faithful copy may change: case, whitespace, Unicode compatibility
    forms (non-breaking spaces, ligatures) and typographic quotes and dashes."""
    text = unicodedata.normalize("NFKC", text).translate(TYPOGRAPHY)
    return " ".join(text.casefold().split())


FULLWIDTH_DIGITS = {0xFF10 + n: ord("0") + n for n in range(10)}


def numbers(text: str) -> set[str]:
    """Digit strings in `text`, with thousands separators and trailing dots removed."""
    found: set[str] = set()
    # Fold full-width digits only. NFKC over the text would turn `m²` and `CO₂` into numbers.
    for match in NUMBER.findall(text.translate(FULLWIDTH_DIGITS)):
        value = match
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", value):
            value = value.replace(",", "")
        found.add(value)
    return found


def load_context(payload) -> dict[str, str]:
    chunks = payload.get("chunks") if isinstance(payload, dict) else None
    if not isinstance(chunks, list):
        raise InputError("context: expected an object with a 'chunks' list")
    by_id: dict[str, str] = {}
    for index, chunk in enumerate(chunks):
        chunk_id = chunk.get("id") if isinstance(chunk, dict) else None
        text = chunk.get("text") if isinstance(chunk, dict) else None
        if not isinstance(chunk_id, str) or not chunk_id or not isinstance(text, str):
            raise InputError(f"context: chunks[{index}] needs string 'id' and 'text'")
        if chunk_id in by_id:
            raise InputError(f"context: duplicate chunk id {chunk_id!r}")
        by_id[chunk_id] = text
    return by_id


def load_answer(payload) -> tuple[bool, list[dict]]:
    if not isinstance(payload, dict):
        raise InputError("answer: expected an object")
    abstained = payload.get("abstained", False)
    if not isinstance(abstained, bool):
        raise InputError("answer: 'abstained' must be true or false")
    claims = payload.get("claims", [])
    if not isinstance(claims, list):
        raise InputError("answer: 'claims' must be a list")
    clean: list[dict] = []
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str):
            raise InputError(f"answer: claims[{index}] needs a string 'text'")
        citations = claim.get("citations", [])
        if not isinstance(citations, list) or any(not isinstance(item, dict) for item in citations):
            raise InputError(f"answer: claims[{index}].citations must be a list of objects")
        clean.append({"text": claim["text"], "citations": citations})
    return abstained, clean


def finding(code: str, severity: str, where: str, message: str, fix: str) -> dict:
    return {"id": code, "severity": severity, "where": where, "message": message, "fix": fix}


def check(abstained: bool, claims: list[dict], context: dict[str, str]) -> dict:
    findings: list[dict] = []
    normalized = {chunk_id: normalize(text) for chunk_id, text in context.items()}
    cited: set[str] = set()
    total_citations = 0
    verified = 0

    if abstained and claims:
        findings.append(finding(
            "RAG-CITE-007", "high", "answer",
            "answer is marked abstained but still contains claims",
            "Either abstain with no claims, or clear the flag and cite every claim.",
        ))
    if not abstained and not claims:
        findings.append(finding(
            "RAG-CITE-007", "high", "answer",
            "answer has no claims and is not marked abstained",
            "Return claims with citations, or set abstained to true.",
        ))

    for index, claim in enumerate(claims):
        where = f"claims[{index}]"
        citations = claim["citations"]
        if not citations:
            findings.append(finding(
                "RAG-CITE-003", "high", where,
                "claim has no citation",
                "Cite a chunk with a verbatim quote, or remove the claim.",
            ))
            continue
        cited_texts: list[str] = []
        for number, citation in enumerate(citations):
            total_citations += 1
            spot = f"{where}.citations[{number}]"
            chunk_id = citation.get("chunk_id")
            quote = citation.get("quote")
            if not isinstance(chunk_id, str) or chunk_id not in context:
                findings.append(finding(
                    "RAG-CITE-001", "high", spot,
                    f"cites chunk {chunk_id!r}, which is not in the provided context",
                    "Cite only chunks that were in the prompt; an unknown id usually means an invented source.",
                ))
                continue
            cited.add(chunk_id)
            cited_texts.append(context[chunk_id])
            if not isinstance(quote, str) or not normalize(quote):  # invisible characters are not a quote
                findings.append(finding(
                    "RAG-CITE-002", "high", spot,
                    f"citation of {chunk_id!r} has no quote",
                    "Add the exact span from the chunk that supports the claim.",
                ))
                continue
            if normalize(quote) not in normalized[chunk_id]:
                findings.append(finding(
                    "RAG-CITE-002", "high", spot,
                    f"quote not found in chunk {chunk_id!r}",
                    "Copy the span verbatim; paraphrased or stitched quotes cannot be verified.",
                ))
                continue
            verified += 1
            if len(quote.split()) < MIN_QUOTE_WORDS:
                findings.append(finding(
                    "RAG-CITE-005", "low", spot,
                    f"quote has fewer than {MIN_QUOTE_WORDS} words, which matches almost anywhere",
                    "Quote a span long enough to carry the fact.",
                ))
        if cited_texts:
            available: set[str] = set()
            for text in cited_texts:
                available |= numbers(text)
            unsupported = sorted(numbers(claim["text"]) - available)
            if unsupported:
                findings.append(finding(
                    "RAG-CITE-004", "medium", where,
                    "number(s) not present in any cited chunk: " + ", ".join(unsupported),
                    "Cite the chunk that states the figure, or show the calculation and mark it as derived.",
                ))

    for chunk_id in context:
        if chunk_id not in cited:
            findings.append(finding(
                "RAG-CITE-006", "info", chunk_id,
                "context chunk is never cited",
                "No action needed for one answer. If most context is never cited, send fewer chunks.",
            ))

    counts = {level: 0 for level in ("high", "medium", "low", "info")}
    for item in findings:
        counts[item["severity"]] += 1
    findings.sort(key=lambda item: -SEVERITY_ORDER[item["severity"]])
    return {
        "tool": "citation_check",
        "summary": {
            "abstained": abstained,
            "claims": len(claims),
            "citations": total_citations,
            "quotes_verified": verified,
            "context_chunks": len(context),
            "context_chunks_cited": len(cited),
            "findings_by_severity": counts,
        },
        "findings": findings,
        "note": "A verified quote shows the words are in the chunk, not that they support the claim.",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Check claim-level citations against the provided context. Prints JSON.")
    parser.add_argument("--answer", required=True, help="answer JSON with claims and citations, or - for stdin")
    parser.add_argument("--context", required=True, help="context JSON with the chunks that were in the prompt")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info"], default="high",
                        help="exit 1 when a finding has this severity or higher (default high)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        context = load_context(read_json(args.context))
        abstained, claims = load_answer(read_json(args.answer))
    except InputError as exc:
        print(json.dumps({"tool": "citation_check", "error": str(exc)}, indent=2))
        return 2
    report = check(abstained, claims, context)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    threshold = SEVERITY_ORDER[args.fail_on]
    return 1 if any(SEVERITY_ORDER[item["severity"]] >= threshold for item in report["findings"]) else 0


if __name__ == "__main__":
    sys.exit(main())
