#!/usr/bin/env python3
"""Score a retrieval run against graded relevance labels.

Inputs
    --qrels  {"q1": {"c3": 1, "c9": 2}}   graded labels; missing or 0 = not relevant
             A qrels text file also works: BEIR (query-id, corpus-id, score,
             tab separated, with a header) or TREC (qid iter docid rel).
    --run    {"run": {"q1": [{"id": "c1", "score": 1.23}, ...]}}
             The order of each list is the ranking. Scores are ignored.

Metrics, per query and cutoff k (R = documents with grade > 0, top = first k of the run)
    recall@k     |R in top| / |R|
    hit@k        1 if any document of R is in top, else 0
    precision@k  |R in top| / k   (k in the denominator even if fewer were returned)
    mrr@k        1 / rank of the first document of R in top, 0 if there is none
    ndcg@k       DCG@k / IDCG@k with linear gain and a log2 discount:
                     DCG@k = sum for rank r = 1..k of grade(r) / log2(r + 1)
                 IDCG@k is the DCG of the qrels grades sorted high to low and
                 cut at k. This is the form trec_eval computes for ndcg_cut.
                 Tools that use the exponential gain 2^grade - 1 give different
                 numbers on graded labels; the two agree on binary labels.
                 Cumulated gain comes from Jarvelin and Kekalainen (2002).

Aggregation
    Mean over scored queries, with a seeded percentile bootstrap 95% interval
    (queries resampled with replacement). Queries in the qrels but absent from
    the run are scored as zero and listed. Queries without any relevant
    document are excluded from the means and listed, because recall and nDCG
    are undefined for them.

--compare OTHER_RUN --metric ndcg@10
    Paired bootstrap on per-query differences (other minus run): mean
    difference, 95% interval, and whether the interval excludes zero.

What it does not do
- It does not judge answers, only rankings against the labels it is given.
- Unlabeled documents count as not relevant, so incomplete labels understate
  every metric.
- The interval reflects query sampling only. It says nothing about label
  noise, and it is unreliable for very small query sets.

Exit codes: 0 success, 2 unusable input.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys

METRICS = ("recall", "hit", "precision", "mrr", "ndcg")
DIGITS = 6
SMALL_SAMPLE = 30


class InputError(Exception):
    """Raised when the input cannot be scored."""


def read_json(path: str, tabular: bool = False):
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
    if tabular and not raw.lstrip().startswith(("{", "[")):
        return parse_qrels_table(raw, name)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise InputError(f"{name}: not valid JSON ({exc.msg})") from exc
    except RecursionError as exc:
        raise InputError(f"{name}: JSON is nested too deeply") from exc


def parse_qrels_table(raw: str, name: str) -> dict[str, dict[str, int]]:
    """Read qrels in the two common text layouts.

    BEIR: `query-id <tab> corpus-id <tab> score`, with a header line.
    TREC: `query-id iteration doc-id relevance`, whitespace separated.
    """
    qrels: dict[str, dict[str, int]] = {}
    for number, line in enumerate(raw.splitlines(), start=1):
        fields = line.split("\t") if "\t" in line else line.split()
        if not fields or not line.strip():
            continue
        if len(fields) == 3:
            qid, doc_id, grade = fields
        elif len(fields) == 4:
            qid, _, doc_id, grade = fields
        else:
            raise InputError(f"{name} line {number}: expected 3 (BEIR) or 4 (TREC) columns, found {len(fields)}")
        try:
            value = int(grade)
        except ValueError:
            if number == 1:
                continue  # header line
            raise InputError(f"{name} line {number}: relevance {grade!r} is not an integer") from None
        qrels.setdefault(qid.strip(), {})[doc_id.strip()] = max(value, 0)  # TREC uses negative grades for "judged bad"
    return qrels


def load_qrels(payload) -> dict[str, dict[str, int]]:
    if not isinstance(payload, dict):
        raise InputError("qrels: expected an object of query id to {doc id: grade}")
    qrels: dict[str, dict[str, int]] = {}
    for qid, labels in payload.items():
        if not isinstance(labels, dict):
            raise InputError(f"qrels[{qid!r}] must be an object")
        clean: dict[str, int] = {}
        for doc_id, grade in labels.items():
            if isinstance(grade, bool) or not isinstance(grade, int) or grade < 0:
                raise InputError(f"qrels[{qid!r}][{doc_id!r}] must be a non-negative integer grade")
            if grade > 0:
                clean[doc_id] = grade
        qrels[qid] = clean
    if not qrels:
        raise InputError("qrels: no queries")
    return qrels


def load_run(payload, name: str = "run") -> dict[str, list[str]]:
    run = payload.get("run") if isinstance(payload, dict) else None
    if not isinstance(run, dict):
        raise InputError(f"{name}: expected an object with a 'run' object")
    ranked: dict[str, list[str]] = {}
    for qid, entries in run.items():
        if not isinstance(entries, list):
            raise InputError(f"{name}[{qid!r}] must be a list")
        ids: list[str] = []
        seen: set[str] = set()
        for entry in entries:
            doc_id = entry.get("id") if isinstance(entry, dict) else None
            if not isinstance(doc_id, str) or not doc_id:
                raise InputError(f"{name}[{qid!r}] entries need a string 'id'")
            if doc_id in seen:
                raise InputError(f"{name}[{qid!r}] lists {doc_id!r} twice")
            seen.add(doc_id)
            ids.append(doc_id)
        ranked[qid] = ids
    return ranked


def parse_cutoffs(text: str) -> list[int]:
    try:
        cutoffs = sorted({int(part) for part in text.split(",") if part.strip()})
    except ValueError as exc:
        raise InputError("--k must be comma-separated positive integers") from exc
    if not cutoffs or cutoffs[0] < 1:
        raise InputError("--k must be comma-separated positive integers")
    return cutoffs


def parse_metric(text: str) -> tuple[str, int]:
    name, _, cutoff = text.lower().partition("@")
    if name not in METRICS or not (cutoff.isascii() and cutoff.isdigit()) or int(cutoff) < 1:
        raise InputError(f"--metric must look like ndcg@10, with one of {', '.join(METRICS)}")
    return name, int(cutoff)


def dcg(grades: list[int]) -> float:
    return sum(grade / math.log2(rank + 1) for rank, grade in enumerate(grades, start=1))


def score_query(relevant: dict[str, int], ranked: list[str], k: int) -> dict[str, float]:
    """Metrics for one query at cutoff k. `relevant` must be non-empty with grades > 0."""
    top = ranked[:k]
    grades = [relevant.get(doc_id, 0) for doc_id in top]
    found = sum(1 for grade in grades if grade > 0)
    first = next((rank for rank, grade in enumerate(grades, start=1) if grade > 0), None)
    ideal = dcg(sorted(relevant.values(), reverse=True)[:k])
    return {
        "recall": found / len(relevant),
        "hit": 1.0 if found else 0.0,
        "precision": found / k,
        "mrr": 1.0 / first if first else 0.0,
        "ndcg": dcg(grades) / ideal if ideal else 0.0,
    }


def per_query_scores(qrels: dict, run: dict, cutoffs: list[int]) -> tuple[dict[str, dict[str, float]], list[str], list[str]]:
    """Return ({qid: {"metric@k": value}}, missing_from_run, no_relevant)."""
    scores: dict[str, dict[str, float]] = {}
    missing: list[str] = []
    empty: list[str] = []
    for qid in sorted(qrels):
        relevant = qrels[qid]
        if not relevant:
            empty.append(qid)
            continue
        if qid not in run:
            missing.append(qid)
        ranked = run.get(qid, [])
        row: dict[str, float] = {}
        for k in cutoffs:
            for name, value in score_query(relevant, ranked, k).items():
                row[f"{name}@{k}"] = value
        scores[qid] = row
    return scores, missing, empty


def resample_indices(n: int, resamples: int, seed: int) -> list[list[int]]:
    rng = random.Random(seed)
    return [[rng.randrange(n) for _ in range(n)] for _ in range(resamples)]


def interval(values: list[float], samples: list[list[int]]) -> list[float]:
    """Percentile bootstrap 95% interval of the mean of `values`."""
    n = len(values)
    means = sorted(sum(values[i] for i in sample) / n for sample in samples)
    low = means[int(math.floor(0.025 * (len(means) - 1)))]
    high = means[int(math.ceil(0.975 * (len(means) - 1)))]
    return [round(low, DIGITS), round(high, DIGITS)]


def evaluate(qrels: dict, run: dict, cutoffs: list[int], resamples: int = 2000, seed: int = 0, per_query: bool = False) -> dict:
    scores, missing, empty = per_query_scores(qrels, run, cutoffs)
    if not scores:
        raise InputError("no query has a relevant document, so nothing can be scored")
    qids = sorted(scores)
    samples = resample_indices(len(qids), resamples, seed)
    metrics: dict[str, dict] = {}
    for k in cutoffs:
        for name in METRICS:
            key = f"{name}@{k}"
            values = [scores[qid][key] for qid in qids]
            metrics[key] = {"mean": round(sum(values) / len(values), DIGITS), "ci95": interval(values, samples)}
    report = {
        "tool": "retrieval_metrics",
        "params": {"k": cutoffs, "resamples": resamples, "seed": seed},
        "queries": {
            "scored": len(qids),
            "missing_from_run": missing,
            "no_relevant_documents": empty,
            "in_run_but_not_in_qrels": sorted(qid for qid in run if qid not in qrels),
        },
        "metrics": metrics,
        "notes": [],
    }
    if len(qids) < SMALL_SAMPLE:
        report["notes"].append(
            f"Only {len(qids)} scored queries. Treat the intervals as rough; a rule of thumb is to want at least {SMALL_SAMPLE}."
        )
    if missing:
        report["notes"].append("Queries missing from the run were scored as zero on every metric.")
    if per_query:
        report["per_query"] = {qid: {key: round(value, DIGITS) for key, value in scores[qid].items()} for qid in qids}
    return report


def compare(qrels: dict, run: dict, other: dict, metric: str, resamples: int = 2000, seed: int = 0) -> dict:
    """Paired bootstrap of per-query differences, other minus run."""
    name, k = parse_metric(metric)
    key = f"{name}@{k}"
    base, base_missing, _ = per_query_scores(qrels, run, [k])
    cand, cand_missing, _ = per_query_scores(qrels, other, [k])
    if not base:
        raise InputError("no query has a relevant document, so nothing can be compared")
    qids = sorted(base)
    diffs = [cand[qid][key] - base[qid][key] for qid in qids]
    samples = resample_indices(len(qids), resamples, seed)
    low, high = interval(diffs, samples)
    return {
        "metric": key,
        "direction": "other minus run",
        "queries": len(qids),
        "missing_from_run": base_missing,
        "missing_from_other": cand_missing,
        "mean_run": round(sum(base[qid][key] for qid in qids) / len(qids), DIGITS),
        "mean_other": round(sum(cand[qid][key] for qid in qids) / len(qids), DIGITS),
        "mean_difference": round(sum(diffs) / len(diffs), DIGITS),
        "ci95": [low, high],
        "interval_excludes_zero": bool(low > 0 or high < 0),
        "other_better": sum(1 for value in diffs if value > 0),
        "other_worse": sum(1 for value in diffs if value < 0),
        "ties": sum(1 for value in diffs if value == 0),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Retrieval metrics with bootstrap intervals. Prints JSON.")
    parser.add_argument("--qrels", required=True, help="JSON of query id to {doc id: grade}, or a BEIR/TREC qrels text file")
    parser.add_argument("--run", required=True, help='JSON with a "run" object of ranked lists, or - for stdin')
    parser.add_argument("--k", default="1,3,5,10", help="comma-separated cutoffs (default 1,3,5,10)")
    parser.add_argument("--per-query", action="store_true", help="include every query's scores")
    parser.add_argument("--compare", default=None, help="second run file for a paired bootstrap comparison")
    parser.add_argument("--metric", default="ndcg@10", help="metric for --compare (default ndcg@10)")
    parser.add_argument("--resamples", type=int, default=2000, help="bootstrap resamples (default 2000)")
    parser.add_argument("--seed", type=int, default=0, help="random seed (default 0)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.resamples < 1:
            raise InputError("--resamples must be at least 1")
        cutoffs = parse_cutoffs(args.k)
        qrels = load_qrels(read_json(args.qrels, tabular=True))
        run = load_run(read_json(args.run), "run")
        report = evaluate(qrels, run, cutoffs, resamples=args.resamples, seed=args.seed, per_query=args.per_query)
        if args.compare:
            other = load_run(read_json(args.compare), "compare run")
            report["compare"] = compare(qrels, run, other, args.metric, resamples=args.resamples, seed=args.seed)
            if report["compare"]["missing_from_other"]:
                report["notes"].append("Queries missing from the compare run were scored as zero for it.")
    except InputError as exc:
        print(json.dumps({"tool": "retrieval_metrics", "error": str(exc)}, indent=2))
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
