#!/usr/bin/env python3
"""Lexical baseline and rank fusion for hybrid retrieval experiments.

Two subcommands, both printing one JSON document whose "run" key has the shape
    {"run": {"<qid>": [{"id": "c1", "score": 1.23}, ...]}}
so the output can be saved and passed to `fuse` or to a retrieval evaluation.

bm25
    Okapi BM25 over a JSONL corpus ({"id", "text"}) for JSONL queries
    ({"qid", "text"}). BEIR files work as they are: "_id" is accepted for
    either id, and a BEIR "title" is indexed together with the text.
        score(q, d) = sum over distinct query terms t of
            idf(t) * tf(t, d) * (k1 + 1) / (tf(t, d) + k1 * (1 - b + b * |d| / avgdl))
        idf(t) = ln(1 + (N - n_t + 0.5) / (n_t + 0.5))
    The "1 +" inside the logarithm keeps idf non-negative for terms that occur
    in more than half of the documents. Documents that share no term with the
    query are not returned. Ties are broken by id.

fuse
    Reciprocal rank fusion of two or more runs:
        score(d) = sum over runs i of w_i / (k + rank_i(d))
    Ranks start at 1 and come from the order of each list, not from its
    scores, so runs with incomparable score scales can be combined. A document
    absent from a run contributes nothing for that run. Ties are broken by id.
    Each fused document reports its rank and contribution per input run.

What it does not do
- The tokenizer is deliberately plain: lower-cased letter and digit runs, with
  compounds joined by - _ or . kept whole and also split into parts. There is
  no stemming, stop-word list or language analysis.
- It builds an in-memory inverted index on every call. It is a reference
  implementation for experiments on thousands of documents, not a search
  engine.
- It does not embed anything and does not produce a dense run.
- It does not judge quality. Score the runs with a retrieval evaluation.

Exit codes: 0 success, 2 unusable input.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

TOKEN = re.compile(r"[^\W_]+(?:[-_.][^\W_]+)*")
PART = re.compile(r"[^\W_]+")
SCORE_DIGITS = 6


class InputError(Exception):
    """Raised when the input cannot be used."""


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


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for match in TOKEN.finditer(text.lower()):
        token = match.group(0)
        tokens.append(token)
        parts = PART.findall(token)
        if len(parts) > 1:
            tokens.extend(parts)
    return tokens


def load_jsonl(path: str, id_field: str) -> list[dict]:
    records: list[dict] = []
    seen: set[str] = set()
    for number, line in enumerate(read_text(path).split("\n"), start=1):  # not splitlines: U+2028 is legal inside JSON
        if not line.strip():
            continue
        record = parse_json(line, f"{os.path.basename(path)} line {number}")
        if not isinstance(record, dict):
            raise InputError(f"{os.path.basename(path)} line {number}: expected a JSON object")
        key, text = record.get(id_field), record.get("text")
        if key is None and "_id" in record:
            # BEIR layout: {"_id", "title", "text"}. The title is part of the document there.
            key, title = record["_id"], record.get("title")
            if isinstance(title, str) and title.strip() and isinstance(text, str):
                text = f"{title} {text}"
        if not isinstance(key, str) or not key or not isinstance(text, str):
            raise InputError(f"{os.path.basename(path)} line {number}: needs string '{id_field}' and 'text'")
        if key in seen:
            raise InputError(f"{os.path.basename(path)} line {number}: duplicate {id_field} {key!r}")
        seen.add(key)
        records.append({id_field: key, "text": text})
    if not records:
        raise InputError(f"{os.path.basename(path)}: no records")
    return records


class BM25Index:
    """In-memory Okapi BM25 index over (id, text) pairs."""

    def __init__(self, documents: list[tuple[str, str]], k1: float = 1.2, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.doc_ids = [doc_id for doc_id, _ in documents]
        self.term_freqs: list[dict[str, int]] = []
        self.lengths: list[int] = []
        self.doc_freq: dict[str, int] = {}
        self.postings: dict[str, list[tuple[int, int]]] = {}
        for _, text in documents:
            counts: dict[str, int] = {}
            tokens = tokenize(text)
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self.term_freqs.append(counts)
            self.lengths.append(len(tokens))
            for token, count in counts.items():
                self.doc_freq[token] = self.doc_freq.get(token, 0) + 1
                self.postings.setdefault(token, []).append((len(self.lengths) - 1, count))
        self.size = len(documents)
        self.avg_len = sum(self.lengths) / self.size if self.size else 0.0
        self.norms = [self.norm(length) for length in self.lengths]

    def norm(self, length: int) -> float:
        return self.k1 * (1.0 - self.b + self.b * (length / self.avg_len if self.avg_len else 0.0))

    def idf(self, term: str) -> float:
        n_t = self.doc_freq.get(term, 0)
        return math.log(1.0 + (self.size - n_t + 0.5) / (n_t + 0.5))

    def score(self, query: str, index: int) -> float:
        counts = self.term_freqs[index]
        norm = self.norms[index]
        total = 0.0
        for term in sorted(set(tokenize(query))):
            tf = counts.get(term, 0)
            if tf:
                total += self.idf(term) * tf * (self.k1 + 1.0) / (tf + norm)
        return total

    def search(self, query: str, k: int = 10) -> list[dict]:
        # Walk the postings of the query terms instead of scoring every
        # document: only documents that share a term can score above zero.
        # Terms are visited in sorted order, as in score(), so both add the
        # same floats in the same order.
        totals: dict[int, float] = {}
        for term in sorted(set(tokenize(query))):
            postings = self.postings.get(term)
            if not postings:
                continue
            idf, boost, norms = self.idf(term), self.k1 + 1.0, self.norms
            for index, tf in postings:
                totals[index] = totals.get(index, 0.0) + idf * tf * boost / (tf + norms[index])
        scored = [(self.doc_ids[index], value) for index, value in totals.items() if value > 0.0]
        scored.sort(key=lambda item: (-round(item[1], 12), item[0]))
        return [{"id": doc_id, "score": round(value, SCORE_DIGITS)} for doc_id, value in scored[:k]]


def load_run(path: str) -> dict[str, list[str]]:
    """Read a run file and return ranked id lists. List order is the ranking."""
    name = os.path.basename(path)
    payload = parse_json(read_text(path), name)
    run = payload.get("run") if isinstance(payload, dict) else None
    if not isinstance(run, dict):
        raise InputError(f"{name}: expected an object with a 'run' object")
    ranked: dict[str, list[str]] = {}
    for qid, entries in run.items():
        if not isinstance(entries, list):
            raise InputError(f"{name}: run[{qid!r}] must be a list")
        ids: list[str] = []
        seen: set[str] = set()
        for entry in entries:
            doc_id = entry.get("id") if isinstance(entry, dict) else None
            if not isinstance(doc_id, str) or not doc_id:
                raise InputError(f"{name}: run[{qid!r}] entries need a string 'id'")
            if doc_id in seen:
                raise InputError(f"{name}: run[{qid!r}] lists {doc_id!r} twice")
            seen.add(doc_id)
            ids.append(doc_id)
        ranked[qid] = ids
    return ranked


def rrf(rankings: list[list[str]], k: float = 60.0, weights: list[float] | None = None, top: int | None = None) -> list[dict]:
    """Fuse ranked id lists for one query. Returns documents with per-run contributions."""
    if weights is None:
        weights = [1.0] * len(rankings)
    if len(weights) != len(rankings):
        raise InputError(f"{len(weights)} weights for {len(rankings)} runs")
    totals: dict[str, float] = {}
    parts: dict[str, dict[str, dict]] = {}
    for index, ranking in enumerate(rankings):
        label = f"run_{index + 1}"
        for rank, doc_id in enumerate(ranking, start=1):
            contribution = weights[index] / (k + rank)
            totals[doc_id] = totals.get(doc_id, 0.0) + contribution
            parts.setdefault(doc_id, {})[label] = {"rank": rank, "score": round(contribution, SCORE_DIGITS)}
    ordered = sorted(totals, key=lambda doc_id: (-round(totals[doc_id], 12), doc_id))
    if top is not None:
        ordered = ordered[:top]
    return [
        {"id": doc_id, "score": round(totals[doc_id], SCORE_DIGITS), "contributions": parts[doc_id]}
        for doc_id in ordered
    ]


def command_bm25(args: argparse.Namespace) -> dict:
    if args.k < 1:
        raise InputError("--k must be at least 1")
    if not (math.isfinite(args.k1) and args.k1 >= 0 and 0.0 <= args.b <= 1.0):
        raise InputError("--k1 must be a non-negative finite number and --b must be in [0, 1]")
    corpus = load_jsonl(args.corpus, "id")
    queries = load_jsonl(args.queries, "qid")
    index = BM25Index([(doc["id"], doc["text"]) for doc in corpus], k1=args.k1, b=args.b)
    return {
        "tool": "hybrid_search bm25",
        "params": {"k": args.k, "k1": args.k1, "b": args.b},
        "corpus": {"documents": index.size, "average_length_tokens": round(index.avg_len, 3)},
        "run": {query["qid"]: index.search(query["text"], args.k) for query in queries},
    }


def command_fuse(args: argparse.Namespace) -> dict:
    if len(args.runs) < 2:
        raise InputError("fuse needs at least two run files")
    if not (math.isfinite(args.k) and args.k >= 0) or args.top < 1:
        raise InputError("--k must be a non-negative finite number and --top at least 1")
    if args.weights is None:
        weights = [1.0] * len(args.runs)
    else:
        try:
            weights = [float(value) for value in args.weights.split(",")]
        except ValueError as exc:
            raise InputError("--weights must be comma-separated numbers") from exc
        if len(weights) != len(args.runs) or any(not (math.isfinite(value) and value >= 0) for value in weights):
            raise InputError("--weights needs one non-negative finite number per run")
    runs = [load_run(path) for path in args.runs]
    qids = sorted({qid for run in runs for qid in run})
    return {
        "tool": "hybrid_search fuse",
        "params": {"k": args.k, "top": args.top},
        "inputs": [
            {"label": f"run_{index + 1}", "source": os.path.basename(path), "weight": weights[index]}
            for index, path in enumerate(args.runs)
        ],
        "run": {qid: rrf([run.get(qid, []) for run in runs], k=args.k, weights=weights, top=args.top) for qid in qids},
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="BM25 baseline and reciprocal rank fusion. Prints JSON.")
    commands = parser.add_subparsers(dest="command", required=True)

    bm25 = commands.add_parser("bm25", help="rank a JSONL corpus for JSONL queries with Okapi BM25")
    bm25.add_argument("--corpus", required=True, help='JSONL of {"id", "text"} (or BEIR {"_id", "title", "text"}), or - for stdin')
    bm25.add_argument("--queries", required=True, help='JSONL of {"qid", "text"} (or BEIR {"_id", "text"})')
    bm25.add_argument("--k", type=int, default=10, help="results per query (default 10)")
    bm25.add_argument("--k1", type=float, default=1.2, help="term-frequency saturation (default 1.2)")
    bm25.add_argument("--b", type=float, default=0.75, help="length normalization, 0 to 1 (default 0.75)")
    bm25.set_defaults(handler=command_bm25)

    fuse = commands.add_parser("fuse", help="combine run files with reciprocal rank fusion")
    fuse.add_argument("runs", nargs="+", help="two or more run JSON files; list order is the ranking")
    fuse.add_argument("--k", type=float, default=60.0, help="rank constant (default 60)")
    fuse.add_argument("--weights", default=None, help="comma-separated weight per run (default all 1)")
    fuse.add_argument("--top", type=int, default=10, help="fused results per query (default 10)")
    fuse.set_defaults(handler=command_fuse)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        report = args.handler(args)
    except InputError as exc:
        print(json.dumps({"tool": f"hybrid_search {args.command}", "error": str(exc)}, indent=2))
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
