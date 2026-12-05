#!/usr/bin/env python3
"""Run the bundled RAG and ops scripts on real-world inputs and record what they did.

This is a maintainer tool, not a bundled skill script: it uses the network
(public datasets and public GitHub repositories), subprocesses (the bundled
scripts, gh, docker, actionlint, kubectl, kind) and writes files. All
downloaded data stays in --workdir, outside the repository. Only numbers,
names and commit SHAs are written to evals/realworld/results.json.

Stages (run one or several, in this order):
    rag       BEIR SciFact and NFCorpus: BM25, a second ranker, rank fusion,
              metrics with a paired bootstrap; chunk audit, citation check
              and failure triage on data derived from the same corpus
    collect   fetch Dockerfiles, workflows and Kubernetes manifests from the
              pinned repositories in evals/realworld/repos.json
    lint      run the three linters over the collected files, compare with
              actionlint and hadolint where they are installed
    cluster   create a throwaway kind cluster, deploy broken workloads,
              run pod_triage.py and manifest_lint.py on its output, delete it

    python3 scripts/eval_realworld.py --workdir /path/outside/the/repo rag collect lint cluster

Each stage replaces its own section of evals/realworld/results.json.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import platform
import random
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "evals" / "realworld"
RESULTS = OUT_DIR / "results.json"
SKILLS = ROOT / "skills"
HYBRID = SKILLS / "rag-hybrid-retrieval/scripts/hybrid_search.py"
METRICS = SKILLS / "rag-retrieval-eval/scripts/retrieval_metrics.py"
CHUNK_AUDIT = SKILLS / "rag-chunking-audit/scripts/chunk_audit.py"
CITATION = SKILLS / "rag-grounded-answers/scripts/citation_check.py"
RAG_TRIAGE = SKILLS / "rag-failure-triage/scripts/rag_triage.py"
DOCKER_LINT = SKILLS / "dockerfile-review/scripts/dockerfile_lint.py"
WORKFLOW_LINT = SKILLS / "github-actions-hardening/scripts/workflow_lint.py"
MANIFEST_LINT = SKILLS / "k8s-manifest-review/scripts/manifest_lint.py"
POD_TRIAGE = SKILLS / "k8s-workload-triage/scripts/pod_triage.py"

USER_AGENT = "skills-realworld-eval/1.0"
KIND_CLUSTER = "egecan-skills-test"
KIND_CONTEXT = "kind-" + KIND_CLUSTER

# Published BM25 baselines used as a sanity check of the implementation.
BEIR_ZIP = "https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/{name}.zip"

# BM25 column of Table 2 (nDCG@10) and the Recall@100 table of the BEIR paper.
PUBLISHED = {
    "source": "Thakur et al., BEIR: A Heterogeneous Benchmark for Zero-shot Evaluation of Information Retrieval "
              "Models, NeurIPS 2021 Datasets and Benchmarks, https://arxiv.org/abs/2104.08663 "
              "(read from https://ar5iv.labs.arxiv.org/html/2104.08663)",
    "system": "Anserini BM25 over title and text, with the Lucene English analyzer (stemming and stop words)",
    "values": {"scifact": {"ndcg@10": 0.665, "recall@100": 0.908}, "nfcorpus": {"ndcg@10": 0.325, "recall@100": 0.250}},
}


# ----------------------------------------------------------------- helpers

def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def download(url: str, target: Path) -> Path:
    if target.exists() and target.stat().st_size > 0:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    target.write_bytes(data)
    return target


def run_script(script: Path, args: list[str], stdin: str | None = None) -> tuple[int, dict | None, float, str]:
    """Run a bundled script. Returns (exit code, parsed JSON or None, seconds, stderr)."""
    started = time.perf_counter()
    proc = subprocess.run([sys.executable, "-I", str(script), *args], input=stdin,
                          capture_output=True, text=True)
    seconds = time.perf_counter() - started
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        payload = None
    return proc.returncode, payload, round(seconds, 3), proc.stderr


def tool_output(command: list[str], **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(command, capture_output=True, text=True, **kwargs)


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def save_section(name: str, value: dict) -> None:
    results = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
    results.setdefault("schema", 1)
    results["generated_by"] = "scripts/eval_realworld.py"
    results["python"] = platform.python_version()
    results["platform"] = f"{platform.system()} {platform.machine()}"
    value = dict(value)
    value["ran_at"] = now()
    results[name] = value
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --------------------------------------------------------------------- rag

SUFFIXES = ("ization", "ations", "ation", "ments", "ment", "ness", "ies", "ing", "ed", "es", "s")


def light_stem(token: str) -> str:
    """Crude suffix stripper, only used to build a second, different ranker."""
    for suffix in SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 3:
            return token[: -len(suffix)]
    return token


STOP = frozenset("a an and are as at be but by for if in into is it no not of on or such that the their then "
                 "there these they this to was will with".split())


def stem_text(text: str) -> str:
    words = re.findall(r"[^\W_]+", text.lower())
    return " ".join(light_stem(word) for word in words if word not in STOP)


def load_beir(name: str, workdir: Path) -> dict:
    """Read corpus, queries and test qrels straight from the official BEIR zip."""
    url = BEIR_ZIP.format(name=name)
    archive = download(url, workdir / "data" / name / f"{name}.zip")
    with zipfile.ZipFile(archive) as bundle:
        def lines(member: str) -> list[str]:
            return bundle.read(f"{name}/{member}").decode("utf-8").splitlines()
        corpus = [json.loads(line) for line in lines("corpus.jsonl") if line.strip()]
        query_rows = [json.loads(line) for line in lines("queries.jsonl") if line.strip()]
        queries = {row["_id"]: row["text"] for row in query_rows}
        qrels_text = bundle.read(f"{name}/qrels/test.tsv").decode("utf-8")
        qrels: dict[str, dict[str, int]] = {}
        for number, line in enumerate(lines("qrels/test.tsv")):
            parts = line.split("\t")
            if len(parts) < 3 or (number == 0 and not parts[2].strip().lstrip("-").isdigit()):
                continue
            qrels.setdefault(parts[0], {})[parts[1]] = int(parts[2])
    return {
        "corpus": corpus, "queries": queries, "qrels": qrels, "query_rows": query_rows, "qrels_text": qrels_text,
        "files": {"url": url, "sha256": sha256(archive), "bytes": archive.stat().st_size},
    }


def metric_means(report: dict, keys: list[str]) -> dict:
    return {key: report["metrics"][key] for key in keys}


def retrieval_experiment(name: str, workdir: Path, top: int = 100) -> tuple[dict, dict]:
    """BM25, a second ranker and their fusion on one BEIR dataset."""
    data = load_beir(name, workdir)
    work = workdir / "out" / name
    test_qids = sorted(qid for qid in data["qrels"] if qid in data["queries"])
    corpus_rows = [{"id": doc["_id"], "text": (doc.get("title", "") + " " + doc["text"]).strip()} for doc in data["corpus"]]
    title_rows = [{"id": doc["_id"], "text": doc.get("title", "")} for doc in data["corpus"]]
    stem_rows = [{"id": row["id"], "text": stem_text(row["text"])} for row in corpus_rows]
    query_rows = [{"qid": qid, "text": data["queries"][qid]} for qid in test_qids]
    stem_queries = [{"qid": row["qid"], "text": stem_text(row["text"])} for row in query_rows]
    # The main run feeds the scripts the BEIR files as published: corpus and
    # queries in BEIR JSONL, qrels as the BEIR TSV. Only the query file is cut
    # down to the test split.
    write_jsonl(work / "corpus.jsonl", data["corpus"])
    write_jsonl(work / "corpus_title.jsonl", title_rows)
    write_jsonl(work / "corpus_stem.jsonl", stem_rows)
    write_jsonl(work / "queries.jsonl", [row for row in data["query_rows"] if row["_id"] in set(test_qids)])
    write_jsonl(work / "queries_stem.jsonl", stem_queries)
    (work / "qrels.tsv").write_text(data["qrels_text"], encoding="utf-8")

    runs = {}
    plan = {
        "bm25": ("corpus.jsonl", "queries.jsonl", "Okapi BM25 (k1=1.2, b=0.75) over title + text, plain tokenizer; "
                                                  "the script read the BEIR corpus, queries and qrels files unconverted"),
        "bm25_title": ("corpus_title.jsonl", "queries.jsonl", "the same BM25 over titles only"),
        "bm25_stem": ("corpus_stem.jsonl", "queries_stem.jsonl",
                      "the same BM25 after a stop-word list and a crude suffix stripper applied by the runner"),
    }
    for label, (corpus_file, query_file, what) in plan.items():
        code, payload, seconds, stderr = run_script(HYBRID, [
            "bm25", "--corpus", str(work / corpus_file), "--queries", str(work / query_file), "--k", str(top)])
        if code != 0 or payload is None:
            raise SystemExit(f"hybrid_search bm25 failed on {name}/{label}: exit {code} {stderr[-300:]}")
        write_json(work / f"run_{label}.json", payload)
        runs[label] = {"what": what, "seconds": seconds, "exit_code": code}
    fusions = {"rrf_bm25+title": ["bm25", "bm25_title"], "rrf_bm25+stem": ["bm25", "bm25_stem"],
               "rrf_all_three": ["bm25", "bm25_title", "bm25_stem"]}
    for label, parts in fusions.items():
        code, payload, seconds, stderr = run_script(HYBRID, [
            "fuse", *[str(work / f"run_{part}.json") for part in parts], "--top", str(top)])
        if code != 0 or payload is None:
            raise SystemExit(f"hybrid_search fuse failed on {name}/{label}: exit {code} {stderr[-300:]}")
        write_json(work / f"run_{label}.json", payload)
        runs[label] = {"what": "reciprocal rank fusion (k=60) of " + " + ".join(parts), "seconds": seconds, "exit_code": code}

    keys = ["ndcg@10", "recall@10", "recall@100", "mrr@10", "hit@1", "precision@10"]
    for label in runs:
        code, report, seconds, stderr = run_script(METRICS, [
            "--qrels", str(work / "qrels.tsv"), "--run", str(work / f"run_{label}.json"), "--k", "1,10,100"])
        if code != 0 or report is None:
            raise SystemExit(f"retrieval_metrics failed on {name}/{label}: exit {code} {stderr[-300:]}")
        runs[label]["metrics"] = metric_means(report, keys)
        runs[label]["metrics_seconds"] = seconds
        runs[label]["queries_scored"] = report["queries"]["scored"]
    comparisons = {}
    for label in list(fusions) + ["bm25_title", "bm25_stem"]:
        code, report, seconds, _ = run_script(METRICS, [
            "--qrels", str(work / "qrels.tsv"), "--run", str(work / "run_bm25.json"),
            "--compare", str(work / f"run_{label}.json"), "--metric", "ndcg@10", "--k", "10"])
        if code != 0 or report is None:
            raise SystemExit(f"retrieval_metrics --compare failed on {name}/{label}")
        comparisons[f"{label} minus bm25"] = report["compare"]
    summary = {
        "dataset": f"BEIR {name} (test split)",
        "files": data["files"],
        "corpus_documents": len(corpus_rows),
        "test_queries": len(test_qids),
        "relevance_judgments": sum(len(v) for v in (data["qrels"][q] for q in test_qids)),
        "depth": top,
        "runs": runs,
        "paired_bootstrap_ndcg@10": comparisons,
    }
    return summary, data



SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9])")
WORD = re.compile(r"[^\W_]+")
TYPOGRAPHY = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                            "−": "-", " ": " ", " ": " ", " ": " ", "‐": "-", "‑": "-"})


def best_sentence(claim: str, text: str) -> str:
    """The sentence of `text` that shares the most distinct words with `claim`."""
    wanted = set(WORD.findall(claim.lower()))
    sentences = [part.strip() for part in SENTENCE_END.split(text) if len(part.split()) >= 4] or [text.strip()]
    return max(sentences, key=lambda part: (len(wanted & set(WORD.findall(part.lower()))), -len(part)))


def citation_experiment(data: dict, workdir: Path, seed: int = 0, script: Path = CITATION) -> dict:
    """Real claims (SciFact queries) cited against their judged evidence abstracts, with planted faults."""
    rng = random.Random(seed)
    work = workdir / "out" / "citation"
    docs = {doc["_id"]: (doc.get("title", "") + ". " + doc["text"]).strip() for doc in data["corpus"]}
    doc_ids = sorted(docs)
    run = json.loads((workdir / "out" / "scifact" / "run_bm25.json").read_text(encoding="utf-8"))["run"]
    variants = ["faithful", "faithful_retyped", "quote_from_other_document", "quote_one_word_changed",
                "cites_chunk_outside_context", "claim_without_citation", "number_changed_in_claim"]
    expected = {"quote_from_other_document": "RAG-CITE-002", "quote_one_word_changed": "RAG-CITE-002",
                "cites_chunk_outside_context": "RAG-CITE-001", "claim_without_citation": "RAG-CITE-003",
                "number_changed_in_claim": "RAG-CITE-004"}
    tally = {name: {"cases": 0, "detected": 0, "exit_1": 0, "other_ids": {}} for name in variants}
    crashes = 0
    seconds = 0.0
    review = []
    for qid in sorted(data["qrels"]):
        gold = sorted(doc for doc, grade in data["qrels"][qid].items() if grade > 0 and doc in docs)
        if not gold or qid not in data["queries"]:
            continue
        claim = data["queries"][qid]
        context_ids = list(dict.fromkeys([gold[0]] + [hit["id"] for hit in run.get(qid, [])[:5]]))
        context_file = work / f"context_{qid}.json"
        write_json(context_file, {"chunks": [{"id": doc_id, "text": docs[doc_id]} for doc_id in context_ids]})
        quote = best_sentence(claim, docs[gold[0]])
        outside = rng.choice([doc_id for doc_id in doc_ids[:400] if doc_id not in context_ids])
        words = quote.split()
        swapped = list(words)
        spot = rng.randrange(len(words))
        swapped[spot] = "unrelated" if words[spot].lower() != "unrelated" else "different"
        digit_sentences = [part for part in SENTENCE_END.split(docs[gold[0]]) if re.search(r"\d", part) and len(part.split()) >= 4]
        cases = {
            "faithful": {"text": claim, "citations": [{"chunk_id": gold[0], "quote": quote}]},
            "quote_from_other_document": {"text": claim, "citations": [
                {"chunk_id": gold[0], "quote": best_sentence(claim, docs[outside])}]},
            "quote_one_word_changed": {"text": claim, "citations": [{"chunk_id": gold[0], "quote": " ".join(swapped)}]},
            "cites_chunk_outside_context": {"text": claim, "citations": [
                {"chunk_id": outside, "quote": best_sentence(claim, docs[outside])}]},
            "claim_without_citation": {"text": claim, "citations": []},
        }
        retyped = " ".join(quote.translate(TYPOGRAPHY).split())
        if retyped != " ".join(quote.split()):
            cases["faithful_retyped"] = {"text": claim, "citations": [{"chunk_id": gold[0], "quote": retyped}]}
        if digit_sentences:
            sentence = digit_sentences[0].strip()
            match = re.search(r"\d+", sentence)
            changed = str(int(match.group(0)) + 7)
            while re.search(rf"(?<!\d){changed}(?!\d)", docs[gold[0]]):
                changed = str(int(changed) + 7)
            cases["number_changed_in_claim"] = {
                "text": sentence[: match.start()] + changed + sentence[match.end():],
                "citations": [{"chunk_id": gold[0], "quote": sentence}]}
        for name, case in cases.items():
            code, report, took, _ = run_script(script, ["--answer", "-", "--context", str(context_file), "--fail-on", "medium"],
                                               stdin=json.dumps({"abstained": False, "claims": [case]}))
            seconds += took
            if report is None or code not in (0, 1):
                crashes += 1
                continue
            ids = sorted({item["id"] for item in report["findings"] if item["severity"] in ("high", "medium")})
            row = tally[name]
            row["cases"] += 1
            row["exit_1"] += int(code == 1)
            if name in expected:
                row["detected"] += int(expected[name] in ids)
            for found in ids:
                if found != expected.get(name):
                    row["other_ids"][found] = row["other_ids"].get(found, 0) + 1
            if name.startswith("faithful") and ids:
                review.append({"qid": qid, "variant": name, "ids": ids, "claim": claim, "quote": case["citations"][0]["quote"],
                               "messages": [item["message"] for item in report["findings"] if item["severity"] != "info"]})
    if script == CITATION:
        write_json(work / "faithful_flagged.json", review)
    out = {"source": "BEIR scifact test claims, each cited against its first judged-relevant abstract; "
                     "context = that abstract plus the BM25 top 5",
           "seed": seed, "crashes": crashes, "script_seconds_total": round(seconds, 1), "variants": {}}
    for name, row in tally.items():
        entry = {"cases": row["cases"]}
        if name in expected:
            entry["expected_id"] = expected[name]
            entry["detected"] = row["detected"]
            entry["detection_rate"] = round(row["detected"] / row["cases"], 4) if row["cases"] else None
        else:
            entry["flagged_high_or_medium"] = row["exit_1"]
            entry["false_alarm_rate"] = round(row["exit_1"] / row["cases"], 4) if row["cases"] else None
        entry["other_high_or_medium_ids"] = row["other_ids"]
        out["variants"][name] = entry
    return out


def triage_experiment(data: dict, workdir: Path, context_size: int = 5, ablate_every: int = 10) -> dict:
    """Stage assignment from real BM25 output, cross-checked against retrieval_metrics.

    There is no generator here, so the reader is an oracle: it answers
    correctly when a gold document is in its context and abstains otherwise.
    Only the retrieval-side stages can therefore occur.
    """
    work = workdir / "out" / "scifact"
    qrels = {qid: {doc for doc, grade in labels.items() if grade > 0}
             for qid, labels in data["qrels"].items() if qid in data["queries"]}
    qids = sorted(qrels)
    ablated = set(qids[::ablate_every])
    removed = {doc for qid in ablated for doc in qrels[qid]}
    corpus = [json.loads(line) for line in (work / "corpus.jsonl").read_text(encoding="utf-8").splitlines()]
    write_jsonl(work / "corpus_ablated.jsonl", [row for row in corpus if row["_id"] not in removed])
    code, payload, _, stderr = run_script(HYBRID, ["bm25", "--corpus", str(work / "corpus_ablated.jsonl"),
                                                   "--queries", str(work / "queries.jsonl"), "--k", "100"])
    if code != 0 or payload is None:
        raise SystemExit("bm25 on the ablated corpus failed: " + stderr[-300:])
    ablated_run = payload["run"]
    full_run = json.loads((work / "run_bm25.json").read_text(encoding="utf-8"))["run"]
    records, expected = [], {"missing-content": 0, "not-retrieved": 0, "dropped-before-context": 0, "ok": 0}
    for qid in qids:
        gold = sorted(qrels[qid])
        indexed = not (set(gold) & removed)
        ranked = [hit["id"] for hit in (full_run if indexed else ablated_run).get(qid, [])]
        context = ranked[:context_size]
        grounded = bool(set(gold) & set(context))
        records.append({"qid": qid, "gold_ids": gold, "gold_in_index": indexed, "retrieved_ids": ranked,
                        "context_ids": context, "answer_correct": grounded, "abstained": not grounded})
        if not indexed:
            expected["missing-content"] += 1
        elif not set(gold) & set(ranked):
            expected["not-retrieved"] += 1
        elif not grounded:
            expected["dropped-before-context"] += 1
        else:
            expected["ok"] += 1
    write_jsonl(work / "triage_records.jsonl", records)
    code, report, seconds, stderr = run_script(RAG_TRIAGE, [str(work / "triage_records.jsonl")])
    if code != 0 or report is None:
        raise SystemExit("rag_triage failed: " + stderr[-300:])
    write_json(work / "triage_report.json", report)
    stages = report.get("summary", {}).get("stages") or report.get("stages") or {}
    counts = {name: (value["count"] if isinstance(value, dict) else value) for name, value in stages.items()}
    return {
        "source": f"BEIR scifact test queries; retrieved = BM25 top 100, context = top {context_size}; for every "
                  f"{ablate_every}th query the judged documents were really removed from the corpus before retrieval",
        "reader": "oracle (correct if a gold document is in the context, abstains otherwise); no generator was run",
        "records": len(records), "seconds": seconds, "exit_code": code,
        "stage_counts_from_script": counts,
        "stage_counts_computed_independently": expected,
        "agree": all(counts.get(name, 0) == value for name, value in expected.items())
                 and sum(counts.values()) == len(records),
    }



CHUNK_DOCS = {"repo": "prometheus/prometheus", "prefix": "docs/", "suffix": ".md"}
MD_FENCE = re.compile(r"^\s*(```|~~~)")
MD_TABLE = re.compile(r"^\s*\|")


def open_before(lines: list[str]) -> list[bool]:
    """open_before[i] is True when line i starts inside a fenced block (a closing fence line counts)."""
    inside, flags = False, []
    for line in lines:
        flags.append(inside)
        if MD_FENCE.match(line):
            inside = not inside
    return flags + [inside]


def fenced_lines(lines: list[str]) -> list[bool]:
    """For each line, True when it is a fence line or lies inside a fenced block."""
    before = open_before(lines)
    return [before[index] or bool(MD_FENCE.match(line)) for index, line in enumerate(lines)]


def fixed_window_chunks(doc_id: str, text: str, lines_per_chunk: int = 12) -> list[dict]:
    """Naive chunker: every N lines, blind to structure. Records what each cut really did."""
    lines = text.splitlines()
    before = open_before(lines)
    inside = fenced_lines(lines)
    chunks = []
    for position, start in enumerate(range(0, len(lines), lines_per_chunk)):
        end = min(start + lines_per_chunk, len(lines))
        body = "\n".join(lines[start:end])
        if not body.strip():
            continue

        def table(index: int) -> bool:
            return 0 <= index < len(lines) and not inside[index] and bool(MD_TABLE.match(lines[index]))

        chunks.append({"id": f"{doc_id}#w{position}", "doc_id": doc_id, "position": position, "text": body,
                       "truth": {"cut_in_code": before[start] or before[end],
                                 # rows without their header, or a header whose rows went to the next chunk
                                 "cut_in_table": (table(start) and table(start - 1))
                                 or (table(end - 1) and table(end) and not (end - 2 >= start and table(end - 2)))}})
    return chunks


def structure_chunks(doc_id: str, text: str, max_words: int = 250) -> list[dict]:
    """Structure-aware chunker: split at headings, keep fenced blocks and tables whole, pack blocks."""
    lines = text.splitlines()
    inside = fenced_lines(lines)
    blocks: list[tuple[str, str]] = []
    heading, current = "", []
    for index, line in enumerate(lines):
        is_heading = not inside[index] and re.match(r"^#{1,6}\s+\S", line)
        if is_heading or (not line.strip() and not inside[index]):
            if current:
                blocks.append((heading, "\n".join(current)))
                current = []
            if is_heading:
                heading = line.lstrip("#").strip()
            continue
        current.append(line)
    if current:
        blocks.append((heading, "\n".join(current)))
    chunks, pending, pending_heading = [], [], None

    def flush() -> None:
        if pending:
            chunks.append({"id": f"{doc_id}#s{len(chunks)}", "doc_id": doc_id, "position": len(chunks),
                           "heading": pending_heading or doc_id, "text": "\n\n".join(pending)})

    for block_heading, body in blocks:
        size = sum(len(part.split()) for part in pending)
        if pending and (block_heading != pending_heading or size + len(body.split()) > max_words):
            flush()
            pending = []
        pending_heading = block_heading
        pending.append(body)
    flush()
    return chunks


def chunk_experiment(workdir: Path, script: Path = CHUNK_AUDIT) -> dict:
    repos = {row["repo"]: row.get("sha") for row in json.loads(REPOS_FILE.read_text(encoding="utf-8"))["repositories"]}
    repo = CHUNK_DOCS["repo"]
    sha = repos.get(repo) or gh_json(f"repos/{repo}/commits/HEAD")["sha"]
    tree = gh_json(f"repos/{repo}/git/trees/{sha}?recursive=1")
    paths = sorted(item["path"] for item in tree["tree"] if item.get("type") == "blob"
                   and item["path"].startswith(CHUNK_DOCS["prefix"]) and item["path"].endswith(CHUNK_DOCS["suffix"]))
    documents = {}
    for path in paths:
        text = fetch_raw(repo, sha, path, workdir / "repos" / repo.replace("/", "__") / sha[:12] / path)
        if text:
            documents[path] = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
    work = workdir / "out" / "chunks"
    out = {"source": f"{repo}@{sha} {CHUNK_DOCS['prefix']}**/*{CHUNK_DOCS['suffix']}", "documents": len(documents),
           "document_words": sum(len(text.split()) for text in documents.values()), "chunkers": {}}
    chunkers = {
        "fixed_12_lines": lambda doc_id, text: fixed_window_chunks(doc_id, text),
        "structure_aware": lambda doc_id, text: structure_chunks(doc_id, text),
    }
    for label, chunker in chunkers.items():
        chunks = [chunk for doc_id, text in sorted(documents.items()) for chunk in chunker(doc_id, text)]
        truth = {chunk["id"]: chunk.pop("truth", None) for chunk in chunks}
        write_jsonl(work / f"{label}.jsonl", chunks)
        code, report, seconds, stderr = run_script(script, [str(work / f"{label}.jsonl"), "--near-dup-max-chunks", "5000"])
        if report is None or code not in (0, 1):
            raise SystemExit(f"chunk_audit failed on {label}: exit {code} {stderr[-300:]}")
        if script == CHUNK_AUDIT:
            write_json(work / f"{label}.report.json", report)
        per_rule: dict[str, int] = {}
        flagged: dict[str, set[str]] = {}
        for item in report["findings"]:
            per_rule[item["id"]] = per_rule.get(item["id"], 0) + 1
            flagged.setdefault(item["id"], set()).add(item["where"])
        entry = {"chunks": len(chunks), "seconds": seconds, "exit_code": code, "words": report["summary"]["words"],
                 "findings_per_rule": dict(sorted(per_rule.items()))}
        if label == "fixed_12_lines":
            for rule, key in (("RAG-CHUNK-005", "cut_in_code"), ("RAG-CHUNK-006", "cut_in_table")):
                positives = {chunk_id for chunk_id, value in truth.items() if value and value[key]}
                hits = flagged.get(rule, set())
                entry[f"{rule}_vs_known_cuts"] = {
                    "truth": f"chunks where the chunker recorded {key}", "known": len(positives), "flagged": len(hits),
                    "true_positives": len(hits & positives),
                    "recall": round(len(hits & positives) / len(positives), 4) if positives else None,
                    "precision": round(len(hits & positives) / len(hits), 4) if hits else None}
        out["chunkers"][label] = entry
    return out



# ----------------------------------------------------------------- collect

REPOS_FILE = OUT_DIR / "repos.json"
CAPS = {"dockerfile": 4, "workflow": 4, "manifest": 5}
WORKLOAD_KIND = re.compile(r"^kind:\s*[\"']?(Deployment|StatefulSet|DaemonSet|ReplicaSet|Job|CronJob|Pod)\b", re.M)
SKIP_PATH = re.compile(r"(^|/)(vendor|node_modules|third_party|testdata|templates|charts?|helm)(/|$)", re.I)


def classify_path(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if re.fullmatch(r"\.github/workflows/[^/]+\.ya?ml", path):
        return "workflow"
    if SKIP_PATH.search(path):
        return None
    if name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile") or name.endswith(".dockerfile"):
        return None if name.endswith((".dockerignore", ".tmpl", ".template", ".j2", ".in")) else "dockerfile"
    if name.endswith((".yaml", ".yml")) and not path.startswith(".github/"):
        return "manifest"
    return None


def gh_json(endpoint: str):
    proc = tool_output(["gh", "api", endpoint])
    if proc.returncode != 0:
        raise SystemExit(f"gh api {endpoint} failed: {proc.stderr.strip()[:200]}")
    return json.loads(proc.stdout)


def fetch_raw(repo: str, sha: str, path: str, target: Path) -> str | None:
    if not target.exists():
        url = f"https://raw.githubusercontent.com/{repo}/{sha}/" + urllib.parse.quote(path)
        try:
            download(url, target)
        except OSError:
            return None
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def stage_collect(workdir: Path) -> None:
    """Fetch a capped, deterministic selection of files from each pinned repository."""
    pinned = json.loads(REPOS_FILE.read_text(encoding="utf-8"))
    repos = pinned["repositories"]
    collected, summary = [], []
    for entry in repos:
        repo = entry["repo"]
        sha = entry.get("sha") or gh_json(f"repos/{repo}/commits/HEAD")["sha"]
        entry["sha"] = sha
        tree = gh_json(f"repos/{repo}/git/trees/{sha}?recursive=1")
        paths = sorted((item["path"] for item in tree.get("tree", []) if item.get("type") == "blob"
                        and item.get("size", 0) < 400_000), key=lambda value: (value.count("/"), value))
        counts = {kind: 0 for kind in CAPS}
        tried = 0
        for path in paths:
            kind = classify_path(path)
            if kind is None or counts[kind] >= CAPS[kind]:
                continue
            if kind == "manifest" and tried >= 60:
                continue
            target = workdir / "repos" / repo.replace("/", "__") / sha[:12] / path
            text = fetch_raw(repo, sha, path, target)
            if text is None:
                continue
            if kind == "manifest":
                tried += 1
                if not WORKLOAD_KIND.search(text) or "{{" in text or "apiVersion:" not in text:
                    continue
            if kind == "dockerfile" and not re.search(r"^\s*FROM\s", text, re.M | re.I):
                continue
            if kind == "workflow" and not re.search(r"^jobs:", text, re.M):
                continue
            counts[kind] += 1
            collected.append({"repo": repo, "sha": sha, "path": path, "kind": kind, "local": str(target)})
        summary.append({"repo": repo, "sha": sha, "truncated_tree": bool(tree.get("truncated")), **counts})
    targeted = pinned.get("targeted_workflows", {})
    fetched_targeted = 0
    for entry in targeted.get("files", []):
        target = workdir / "repos" / entry["repo"].replace("/", "__") / entry["sha"][:12] / entry["path"]
        text = fetch_raw(entry["repo"], entry["sha"], entry["path"], target)
        if text is None or not re.search(r"^jobs:", text, re.M):
            continue
        fetched_targeted += 1
        collected.append({"repo": entry["repo"], "sha": entry["sha"], "path": entry["path"], "kind": "workflow_targeted",
                          "why": entry["why"], "local": str(target)})
    write_json(workdir / "out" / "collected.json", collected)
    pinned["repositories"] = repos
    REPOS_FILE.write_text(json.dumps(pinned, indent=2) + "\n", encoding="utf-8")
    totals = {kind: sum(row[kind] for row in summary) for kind in CAPS}
    totals["workflow_targeted"] = fetched_targeted
    save_section("collection", {
        "method": "git tree at the pinned commit, shallowest paths first, at most "
                  + ", ".join(f"{cap} {kind}s" for kind, cap in CAPS.items()) + " per repository",
        "repositories": summary,
        "totals": totals,
        "targeted_workflows": {"method": targeted.get("method"), "queries": targeted.get("queries"),
                               "files": [{key: row[key] for key in ("repo", "sha", "path", "why")}
                                         for row in collected if row["kind"] == "workflow_targeted"]},
        "files": [{key: row[key] for key in ("repo", "path", "kind")} for row in collected if row["kind"] in CAPS],
    })
    print(json.dumps(totals))



# -------------------------------------------------------------------- lint

LABELS_FILE = OUT_DIR / "review-labels.json"

# Runs under `uv run --with pyyaml`: PyYAML is only ever used here, as an
# independent reference, never by a bundled script.
YAML_HELPER = r"""
import json, re, sys
import yaml

FULL_SHA = re.compile(r"^[0-9a-fA-F]{40}$")


def manifest(path):
    docs = [doc for doc in yaml.safe_load_all(open(path, encoding="utf-8")) if isinstance(doc, dict)]
    flat = []
    for doc in docs:
        flat.extend(doc.get("items") or [] if doc.get("kind") == "List" else [doc])
    return flat


def workflow(path):
    doc = yaml.safe_load(open(path, encoding="utf-8"))
    on = doc.get("on", doc.get(True))
    triggers = [on] if isinstance(on, str) else list(on or [])
    jobs = doc.get("jobs") or {}
    facts = {"OPS-GHA-001": [], "OPS-GHA-002": [], "OPS-GHA-003": [], "OPS-GHA-004": [], "OPS-GHA-008": [],
             "OPS-GHA-009": [], "pull_request_target": ["yes"] if "pull_request_target" in triggers else []}

    def uses(value):
        if not isinstance(value, str) or value.startswith(("./", "../")):
            return
        if value.startswith("docker://"):
            if not re.search(r"@sha256:[0-9a-fA-F]{64}$", value):
                facts["OPS-GHA-001"].append(value)
            return
        name, _, ref = value.partition("@")
        if not FULL_SHA.match(ref):
            facts["OPS-GHA-002" if name.split("/")[0].lower() in ("actions", "github") else "OPS-GHA-001"].append(value)

    if "permissions" not in doc and any(isinstance(job, dict) and "permissions" not in job for job in jobs.values()):
        facts["OPS-GHA-003"].append("workflow")
    for scope in [doc.get("permissions")] + [job.get("permissions") for job in jobs.values() if isinstance(job, dict)]:
        if scope == "write-all":
            facts["OPS-GHA-004"].append("write-all")
    for name, job in jobs.items():
        if not isinstance(job, dict):
            continue
        if "uses" in job:
            uses(job["uses"])
        elif "timeout-minutes" not in job:
            facts["OPS-GHA-008"].append(str(name))
        for step in job.get("steps") or []:
            if not isinstance(step, dict) or "uses" not in step:
                continue
            uses(step["uses"])
            if re.match(r"^actions/checkout@", str(step["uses"]), re.I):
                persist = (step.get("with") or {}).get("persist-credentials")
                if str(persist).lower() != "false":
                    facts["OPS-GHA-009"].append(str(step["uses"]))
    return facts


out = {}
for mode, path in zip(sys.argv[1::2], sys.argv[2::2]):
    try:
        out[path] = {"ok": manifest(path) if mode == "manifest" else workflow(path)}
    except Exception as error:  # the reference failing is a result, not a crash of this helper
        out[path] = {"error": type(error).__name__ + ": " + str(error)[:200]}
json.dump(out, sys.stdout)
"""

HADOLINT_PAIRS = {  # our rule -> hadolint rules that state the same thing
    "OPS-DKR-001": ["DL3006", "DL3007"],
    "OPS-DKR-005": ["DL3020"],
    "OPS-DKR-007": ["DL3015"],
    "OPS-DKR-008": ["DL3009"],
    "OPS-DKR-009": ["DL3042"],
    "OPS-DKR-013": ["DL3025"],
    "OPS-DKR-016": ["DL3004"],
}


def yaml_reference(workdir: Path, jobs: list[tuple[str, str]]) -> dict:
    helper = workdir / "tools" / "yaml_helper.py"
    helper.parent.mkdir(parents=True, exist_ok=True)
    helper.write_text(YAML_HELPER, encoding="utf-8")
    out: dict = {}
    for start in range(0, len(jobs), 40):
        args = [value for pair in jobs[start:start + 40] for value in pair]
        proc = tool_output(["uv", "run", "--quiet", "--no-project", "--with", "pyyaml", "python", "-I", str(helper), *args])
        if proc.returncode != 0:
            raise SystemExit("yaml helper failed: " + proc.stderr[-400:])
        out.update(json.loads(proc.stdout))
    return out


def lint_file(script: Path, path: str) -> dict:
    code, report, seconds, stderr = run_script(script, [path, "--fail-on", "none"])
    crashed = report is None or code not in (0, 1, 2) or "Traceback" in stderr
    return {"exit_code": code, "crashed": crashed, "seconds": seconds,
            "error": (report or {}).get("error"), "findings": (report or {}).get("findings", [])}


def finding_key(row: dict, item: dict) -> str:
    return "|".join([row["repo"], row["path"], item["id"], re.sub(r"^.*?(line \d+|:\d+)?$", r"\1", item["where"]) or item["where"],
                     hashlib.sha256(item["message"].encode("utf-8")).hexdigest()[:8]])


def summarize(rows: list[dict], results: dict[str, dict]) -> dict:
    per_rule: dict[str, int] = {}
    files_with: dict[str, int] = {}
    for row in rows:
        seen = set()
        for item in results[row["local"]]["findings"]:
            per_rule[item["id"]] = per_rule.get(item["id"], 0) + 1
            seen.add(item["id"])
        for rule in seen:
            files_with[rule] = files_with.get(rule, 0) + 1
    return {
        "files": len(rows),
        "crashes": sum(int(results[row["local"]]["crashed"]) for row in rows),
        "rejected_as_unusable_exit_2": sorted(f"{row['repo']}:{row['path']}" for row in rows
                                              if results[row["local"]]["exit_code"] == 2),
        "findings": sum(per_rule.values()),
        "findings_per_rule": dict(sorted(per_rule.items())),
        "files_with_rule": dict(sorted(files_with.items())),
        "seconds_total": round(sum(results[row["local"]]["seconds"] for row in rows), 2),
    }


def agreement(pairs: list[tuple[bool, bool]]) -> dict:
    both = sum(1 for ours, theirs in pairs if ours and theirs)
    only_ours = sum(1 for ours, theirs in pairs if ours and not theirs)
    only_theirs = sum(1 for ours, theirs in pairs if theirs and not ours)
    neither = len(pairs) - both - only_ours - only_theirs
    return {"files": len(pairs), "both": both, "only_ours": only_ours, "only_reference": only_theirs, "neither": neither,
            "agreement": round((both + neither) / len(pairs), 4) if pairs else None}


def review_sample(pool: list, kinds: list[str], labels: dict, seed: int, size: int, target: Path) -> dict:
    """Draw the review sample from `pool` and score it with the recorded verdicts."""
    rng = random.Random(seed)  # one stream for all linters, drawn in the order of `kinds`
    sample, out = [], {}
    for kind in kinds:
        mine = [(row, item) for pool_kind, row, item in pool if pool_kind == kind]
        by_rule: dict[str, list] = {}
        for row, item in mine:
            by_rule.setdefault(item["id"], []).append((row, item))
        chosen = []
        for rule in sorted(by_rule):  # a few per rule first, so rare rules are reviewed too
            chosen.extend(rng.sample(by_rule[rule], min(3, len(by_rule[rule]))))
        rest = [pair for pair in mine if pair not in chosen]
        chosen.extend(rng.sample(rest, max(0, min(size - len(chosen), len(rest)))))
        verdicts: dict[str, dict[str, int]] = {}
        for row, item in chosen:
            key = finding_key(row, item)
            sample.append({"key": key, "kind": kind, "local": row.get("source", row["local"]), "finding": item})
            verdict = labels["labels"].get(key, {}).get("verdict")
            if verdict in ("correct", "wrong"):
                verdicts.setdefault(item["id"], {"correct": 0, "wrong": 0})[verdict] += 1
        reviewed = sum(sum(value.values()) for value in verdicts.values())
        right = sum(value["correct"] for value in verdicts.values())
        out[kind] = {"sampled": len(chosen), "reviewed": reviewed, "correct": right,
                     "precision": round(right / reviewed, 4) if reviewed else None,
                     "per_rule": dict(sorted(verdicts.items()))}
    write_json(target, sample)
    return out


def compare_workflows(rows: list[dict], current: dict, reference: dict, entry: dict) -> None:
    """Fill `entry` with the comparison against the YAML-parser reference and against actionlint."""
    # Workflows against a PyYAML-based reference for the structural rules.
    structural = {rule: {"reference": 0, "ours": 0, "matched": 0} for rule in
                  ("OPS-GHA-001", "OPS-GHA-002", "OPS-GHA-003", "OPS-GHA-004", "OPS-GHA-008", "OPS-GHA-009", "pull_request_target")}
    disagreements = []
    reference_failed = []
    for row in rows:
        parsed = reference[row["local"]]
        if "error" in parsed:
            reference_failed.append(f"{row['repo']}:{row['path']}")
            continue
        ours: dict[str, int] = {}
        for item in current[row["local"]]["findings"]:
            rule = "pull_request_target" if item["id"] in ("OPS-GHA-005", "OPS-GHA-006") else item["id"]
            ours[rule] = ours.get(rule, 0) + 1
        if "pull_request_target" in ours:
            ours["pull_request_target"] = 1
        for rule, counts in structural.items():
            expected, got = len(parsed["ok"][rule]), ours.get(rule, 0)
            counts["reference"] += expected
            counts["ours"] += got
            counts["matched"] += min(expected, got)
            if expected != got:
                disagreements.append({"file": f"{row['repo']}:{row['path']}", "rule": rule, "reference": expected, "ours": got})
    for counts in structural.values():
        counts["recall"] = round(counts["matched"] / counts["reference"], 4) if counts["reference"] else None
        counts["precision"] = round(counts["matched"] / counts["ours"], 4) if counts["ours"] else None
    entry["vs_yaml_parser_reference"] = {
        "what": "the same structural rules recomputed from a real YAML parse (PyYAML), compared per file by count",
        "reference_could_not_parse": reference_failed, "rules": structural, "files_disagreeing": disagreements}

    # actionlint: untrusted input in scripts is the one rule both tools state.
    if tool_output(["actionlint", "-version"]).returncode == 0:
        pairs, syntax_errors, details = [], 0, []
        for row in rows:
            proc = tool_output(["actionlint", "-shellcheck=", "-pyflakes=", "-format", "{{json .}}", row["local"]])
            try:
                issues = json.loads(proc.stdout or "[]")
            except json.JSONDecodeError:
                issues = []
            theirs = {issue["line"] for issue in issues if "potentially untrusted" in issue.get("message", "")}
            syntax_errors += sum(1 for issue in issues if issue.get("kind") == "syntax-check")
            mine = {int(item["where"].rsplit(":", 1)[1]) for item in current[row["local"]]["findings"] if item["id"] == "OPS-GHA-007"}
            pairs.append((bool(mine), bool(theirs)))
            if mine != theirs:
                details.append({"file": f"{row['repo']}:{row['path']}", "ours_lines": sorted(mine), "actionlint_lines": sorted(theirs)})
        entry["vs_actionlint"] = {
            "version": tool_output(["actionlint", "-version"]).stdout.split()[0],
            "rule": "OPS-GHA-007 against actionlint's 'potentially untrusted' expression check, per file",
            **agreement(pairs), "files_where_lines_differ": details, "actionlint_syntax_errors": syntax_errors}
    else:
        entry["vs_actionlint"] = {"skipped": "actionlint is not installed"}



def stage_lint(workdir: Path, sample_seed: int = 0, sample_size: int = 40) -> None:
    collected = json.loads((workdir / "out" / "collected.json").read_text(encoding="utf-8"))
    by_kind = {kind: [row for row in collected if row["kind"] == kind]
               for kind in ("dockerfile", "workflow", "workflow_targeted", "manifest")}
    section: dict = {"baseline_commit": BASELINE_COMMIT}
    reference = yaml_reference(workdir, [(row["kind"].split("_")[0], row["local"]) for row in
                                         by_kind["workflow"] + by_kind["workflow_targeted"] + by_kind["manifest"]])

    # Kubernetes manifests: YAML -> JSON with the reference parser, then lint.
    manifests = []
    conversion_failures = []
    for row in by_kind["manifest"]:
        parsed = reference[row["local"]]
        if "error" in parsed:
            conversion_failures.append(f"{row['repo']}:{row['path']}")
            continue
        target = Path(row["local"] + ".json")
        write_json(target, {"apiVersion": "v1", "kind": "List", "items": parsed["ok"]})
        manifests.append({**row, "source": row["local"], "local": str(target)})
    by_kind["manifest"] = manifests
    scripts = {"dockerfile": DOCKER_LINT, "workflow": WORKFLOW_LINT, "workflow_targeted": WORKFLOW_LINT,
               "manifest": MANIFEST_LINT}
    current: dict[str, dict] = {}
    baseline: dict[tuple[str, str], dict] = {}
    review_pool = []
    for kind, script in scripts.items():
        rows = by_kind[kind]
        before_script = baseline_script(script, workdir)
        results = {row["local"]: lint_file(script, row["local"]) for row in rows}
        current.update(results)
        entry = {"current": summarize(rows, results)}
        if before_script is not None:
            before = {row["local"]: lint_file(before_script, row["local"]) for row in rows}
            baseline.update({(kind, key): value for key, value in before.items()})
            entry["baseline"] = summarize(rows, before)
        if kind == "manifest":
            entry["yaml_to_json_failures"] = conversion_failures
        section[kind] = entry
        for row in rows:
            for item in results[row["local"]]["findings"]:
                review_pool.append((kind, row, item))

    for group in ("workflow", "workflow_targeted"):
        compare_workflows(by_kind[group], current, reference, section[group])

    # hadolint through its container image.
    version = tool_output(["docker", "run", "--rm", "hadolint/hadolint", "hadolint", "--version"])
    if version.returncode == 0:
        per_pair = {rule: [] for rule in HADOLINT_PAIRS}
        failures = 0
        hadolint_rules: dict[str, int] = {}
        details = []
        for row in by_kind["dockerfile"]:
            content = Path(row["local"]).read_bytes()
            cache = workdir / "out" / "lint" / "hadolint" / (hashlib.sha256(content).hexdigest() + ".json")
            if not cache.exists():  # the container start dominates the run time, so keep each answer
                proc = subprocess.run(["docker", "run", "--rm", "-i", "hadolint/hadolint", "hadolint", "--no-fail", "-f", "json", "-"],
                                      input=content, capture_output=True)
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_bytes(proc.stdout)
            try:
                issues = json.loads(cache.read_text(encoding="utf-8") or "[]")
            except (json.JSONDecodeError, UnicodeDecodeError):
                failures += 1
                continue
            if any(issue.get("code") == "DL1000" for issue in issues):
                failures += 1
                continue
            theirs = {issue["code"] for issue in issues}
            for code in theirs:
                hadolint_rules[code] = hadolint_rules.get(code, 0) + 1
            mine = {item["id"] for item in current[row["local"]]["findings"]}
            for rule, codes in HADOLINT_PAIRS.items():
                pair = (rule in mine, bool(theirs & set(codes)))
                per_pair[rule].append(pair)
                if pair[0] != pair[1]:
                    details.append({"file": f"{row['repo']}:{row['path']}", "rule": rule,
                                    "ours": pair[0], "hadolint": sorted(theirs & set(codes))})
        section["dockerfile"]["vs_hadolint"] = {
            "version": version.stdout.strip(), "unparsed_by_hadolint": failures,
            "pairs": {rule: {"hadolint_rules": HADOLINT_PAIRS[rule], **agreement(pairs)} for rule, pairs in per_pair.items()},
            "hadolint_files_per_rule": dict(sorted(hadolint_rules.items()))}
        write_json(workdir / "out" / "lint" / "hadolint_disagreements.json", details)
    else:
        section["dockerfile"]["vs_hadolint"] = {"skipped": "docker or the hadolint image is not available"}

    # Seeded samples for manual review; verdicts live in review-labels.json.
    labels = json.loads(LABELS_FILE.read_text(encoding="utf-8")) if LABELS_FILE.exists() else {"labels": {}}
    baseline_pool = [(kind, row, item) for kind in scripts for row in by_kind[kind]
                     for item in baseline.get((kind, row["local"]), {}).get("findings", [])]
    section["manual_review"] = {
        "method": f"seeded sample (seed {sample_seed}) per linter: up to 3 findings per rule, then random up to {sample_size}; "
                  "each sampled finding was checked by reading the source; verdicts are in review-labels.json",
        "baseline": review_sample(baseline_pool, list(scripts), labels, sample_seed, sample_size,
                                  workdir / "out" / "lint" / "review_sample_baseline.json"),
        "current": review_sample(review_pool, list(scripts), labels, sample_seed, sample_size,
                                 workdir / "out" / "lint" / "review_sample.json"),
    }
    save_section("lint", section)
    print(json.dumps({kind: {"files": section[kind]["current"]["files"], "crashes": section[kind]["current"]["crashes"],
                             "findings": section[kind]["current"]["findings"]} for kind in scripts}))



# ----------------------------------------------------------------- cluster

BASELINE_COMMIT = "e7d7429"  # the bundled scripts as they were before they met real data


def baseline_script(script: Path, workdir: Path) -> Path | None:
    """The committed version of a bundled script before the real-world fixes, for before/after numbers."""
    relative = script.relative_to(ROOT).as_posix()
    proc = tool_output(["git", "-C", str(ROOT), "show", f"{BASELINE_COMMIT}:{relative}"])
    if proc.returncode != 0:
        return None
    target = workdir / "baseline" / script.name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(proc.stdout, encoding="utf-8")
    return target


def kubectl(workdir: Path, *args: str) -> subprocess.CompletedProcess:
    """Every call names the throwaway kubeconfig and context explicitly."""
    return tool_output(["kubectl", "--kubeconfig", str(workdir / "cluster" / "kubeconfig"),
                        "--context", KIND_CONTEXT, *args])


def check_snapshot(script: Path, pods_file: Path, events_file: Path | None, expectations: dict[str, str]) -> dict:
    code, report, _, _ = run_script(script, ["--pods", str(pods_file)] + (["--events", str(events_file)] if events_file else []))
    if report is None or code not in (0, 1):
        return {"crashed": True, "exit_code": code}
    ids = {row["pod"].split("/", 1)[1]: row["finding_ids"] for row in report["pods"]}
    text: dict[str, str] = {}
    for item in report["findings"]:
        pod = item["where"].split()[1].split("/", 1)[1]
        text[pod] = text.get(pod, "") + " " + item["message"]
    rows, identified, planted, clean_controls, controls = {}, 0, 0, 0, 0
    for pod, expect in sorted(expectations.items()):
        want, _, needle = expect.partition(":")
        got = ids.get(pod, [])
        if want == "none":
            controls += 1
            ok = not got
            clean_controls += int(ok)
        else:
            planted += 1
            ok = want in got and needle in text.get(pod, "")
            identified += int(ok)
        rows[re.sub(r"-[a-z0-9]{8,10}-[a-z0-9]{5}$|-[a-z0-9]{5}$", "", pod)] = {"expected": expect, "got": got, "ok": ok}
    return {"crashed": False, "exit_code": code, "planted": planted, "identified": identified,
            "controls": controls, "controls_without_findings": clean_controls, "pods": rows}


def stage_cluster(workdir: Path, settle_seconds: int = 150, snapshots: int = 5, gap_seconds: int = 20) -> None:
    """Real kubelet output for planted failures, on a kind cluster that exists only for this run."""
    cluster_dir = workdir / "cluster"
    cluster_dir.mkdir(parents=True, exist_ok=True)
    kubeconfig = cluster_dir / "kubeconfig"
    workloads = OUT_DIR / "cluster" / "broken-workloads.json"
    namespace = "triage-lab"
    section: dict = {"cluster": f"kind cluster {KIND_CLUSTER}, context {KIND_CONTEXT}, own kubeconfig in the workdir",
                     "workloads": workloads.relative_to(ROOT).as_posix()}
    existing = tool_output(["kind", "get", "clusters"]).stdout.split()
    try:
        if KIND_CLUSTER not in existing:
            created = tool_output(["kind", "create", "cluster", "--name", KIND_CLUSTER,
                                   "--kubeconfig", str(kubeconfig), "--wait", "120s"])
            if created.returncode != 0:
                raise SystemExit("kind create cluster failed: " + created.stderr[-400:])
        else:
            exported = tool_output(["kind", "export", "kubeconfig", "--name", KIND_CLUSTER, "--kubeconfig", str(kubeconfig)])
            if exported.returncode != 0:
                raise SystemExit("kind export kubeconfig failed: " + exported.stderr[-400:])
        section["versions"] = {
            "kind": tool_output(["kind", "version"]).stdout.strip(),
            "kubernetes": json.loads(kubectl(workdir, "version", "-o", "json").stdout).get("serverVersion", {}).get("gitVersion"),
        }
        if kubectl(workdir, "get", "namespace", namespace).returncode != 0:
            applied = kubectl(workdir, "apply", "-f", str(workloads))
            if applied.returncode != 0:
                raise SystemExit("kubectl apply failed: " + applied.stderr[-400:])
            time.sleep(settle_seconds)
        section["settle_seconds"] = settle_seconds
        baseline = baseline_script(POD_TRIAGE, workdir)
        rounds = []
        for number in range(1, snapshots + 1):
            pods_file, events_file = cluster_dir / f"pods_{number}.json", cluster_dir / f"events_{number}.json"
            pods_file.write_text(kubectl(workdir, "get", "pods", "-n", namespace, "-o", "json").stdout, encoding="utf-8")
            events_file.write_text(kubectl(workdir, "get", "events", "-n", namespace, "-o", "json").stdout, encoding="utf-8")
            pods = json.loads(pods_file.read_text(encoding="utf-8"))["items"]
            expectations = {pod["metadata"]["name"]: pod["metadata"].get("annotations", {}).get("realworld-eval/expect", "none")
                            for pod in pods}
            states = {}
            for pod in pods:
                for status in pod.get("status", {}).get("containerStatuses", []):
                    state = next(iter(status.get("state", {})), "none")
                    reason = status.get("state", {}).get(state, {}).get("reason")
                    states[re.sub(r"-[a-z0-9]{8,10}-[a-z0-9]{5}$|-[a-z0-9]{5}$", "", pod["metadata"]["name"])] = \
                        f"{pod['status'].get('phase')}/{state}" + (f"/{reason}" if reason else "")
            entry = {"snapshot": number, "container_states": states,
                     "current": check_snapshot(POD_TRIAGE, pods_file, events_file, expectations),
                     "current_without_events": check_snapshot(POD_TRIAGE, pods_file, None, expectations)}
            if baseline is not None:
                entry["baseline"] = check_snapshot(baseline, pods_file, events_file, expectations)
            rounds.append(entry)
            if number < snapshots:
                time.sleep(gap_seconds)
        section["pod_triage"] = {
            "snapshots": rounds,
            "identified_per_snapshot": [f"{row['current'].get('identified')}/{row['current'].get('planted')}" for row in rounds],
            "identified_per_snapshot_without_events": [
                f"{row['current_without_events'].get('identified')}/{row['current_without_events'].get('planted')}" for row in rounds],
            "identified_per_snapshot_baseline": [
                f"{row['baseline'].get('identified')}/{row['baseline'].get('planted')}" for row in rounds if "baseline" in row],
            "baseline_commit": BASELINE_COMMIT,
            "crashes": sum(int(row["current"]["crashed"]) for row in rounds),
        }
        lint_file = cluster_dir / "deploy_svc.json"
        lint_file.write_text(kubectl(workdir, "get", "deploy,svc", "-A", "-o", "json").stdout, encoding="utf-8")
        code, report, seconds, _ = run_script(MANIFEST_LINT, [str(lint_file)])
        per_rule: dict[str, int] = {}
        for item in (report or {}).get("findings", []):
            per_rule[item["id"]] = per_rule.get(item["id"], 0) + 1
        section["manifest_lint_on_live_objects"] = {
            "input": "kubectl get deploy,svc -A -o json", "exit_code": code, "crashed": report is None,
            "objects": (report or {}).get("objects"), "findings_per_rule": dict(sorted(per_rule.items())), "seconds": seconds,
            "orphan_service_found": any(item["id"] == "OPS-K8S-019" and "orphan" in item["where"]
                                        for item in (report or {}).get("findings", [])),
        }
    finally:
        deleted = tool_output(["kind", "delete", "cluster", "--name", KIND_CLUSTER, "--kubeconfig", str(kubeconfig)])
        section["cluster_deleted"] = deleted.returncode == 0 and KIND_CLUSTER not in tool_output(["kind", "get", "clusters"]).stdout.split()
        save_section("cluster", section)
    print(json.dumps({"identified": section.get("pod_triage", {}).get("identified_per_snapshot"),
                      "deleted": section["cluster_deleted"]}))


def stage_rag(workdir: Path) -> None:
    section: dict = {"retrieval": {}, "published_bm25_baseline": PUBLISHED, "baseline_commit": BASELINE_COMMIT}
    datasets = {}
    for name in ("scifact", "nfcorpus"):
        summary, datasets[name] = retrieval_experiment(name, workdir)
        summary["published_bm25"] = PUBLISHED["values"][name]
        summary["ndcg@10_minus_published"] = round(
            summary["runs"]["bm25"]["metrics"]["ndcg@10"]["mean"] - PUBLISHED["values"][name]["ndcg@10"], 4)
        section["retrieval"][name] = summary
        before = baseline_script(HYBRID, workdir)
        if before is not None:
            # The committed script reads only its own layout, so it gets a converted copy of the same data.
            work = workdir / "out" / name
            write_jsonl(work / "corpus_native.jsonl", [{"id": doc["_id"], "text": (doc.get("title", "") + " " + doc["text"]).strip()}
                                                      for doc in datasets[name]["corpus"]])
            write_jsonl(work / "queries_native.jsonl", [{"qid": row["_id"], "text": row["text"]} for row in
                                                       datasets[name]["query_rows"] if row["_id"] in datasets[name]["qrels"]])
            code, payload, seconds, _ = run_script(before, ["bm25", "--corpus", str(work / "corpus_native.jsonl"),
                                                            "--queries", str(work / "queries_native.jsonl"), "--k", "100"])
            now_run = json.loads((work / "run_bm25.json").read_text(encoding="utf-8"))["run"]
            summary["bm25_before_inverted_index"] = {
                "seconds": seconds, "exit_code": code,
                "same_ranking_and_scores_as_current": payload is not None and payload["run"] == now_run}
    section["failure_triage"] = triage_experiment(datasets["scifact"], workdir)
    section["citation_check"] = citation_experiment(datasets["scifact"], workdir)
    section["chunk_audit"] = chunk_experiment(workdir)
    before = baseline_script(CITATION, workdir)
    if before is not None:
        old = citation_experiment(datasets["scifact"], workdir, script=before)
        section["citation_check"]["baseline"] = {name: {key: value for key, value in row.items() if key != "other_high_or_medium_ids"}
                                                 for name, row in old["variants"].items()}
    before = baseline_script(CHUNK_AUDIT, workdir)
    if before is not None:
        old = chunk_experiment(workdir, script=before)
        section["chunk_audit"]["baseline"] = {
            label: {key: value for key, value in row.items() if key in (
                "findings_per_rule", "RAG-CHUNK-005_vs_known_cuts", "RAG-CHUNK-006_vs_known_cuts")}
            for label, row in old["chunkers"].items()}
    save_section("rag", section)
    print(json.dumps({name: row["runs"]["bm25"]["metrics"]["ndcg@10"]["mean"] for name, row in section["retrieval"].items()}))


STAGES = {"rag": stage_rag, "collect": stage_collect, "lint": stage_lint, "cluster": stage_cluster}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the bundled RAG and ops scripts on real-world inputs.")
    parser.add_argument("stages", nargs="+", choices=list(STAGES), help="stages to run, in order")
    parser.add_argument("--workdir", required=True, help="directory outside the repository for downloads and outputs")
    args = parser.parse_args(argv)
    workdir = Path(args.workdir).resolve()
    if ROOT == workdir or ROOT in workdir.parents:
        parser.error("--workdir must be outside the repository")
    workdir.mkdir(parents=True, exist_ok=True)
    for stage in args.stages:
        STAGES[stage](workdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
