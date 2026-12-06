"""Tests for the scripts bundled with the rag pack.

Every check and metric has a failing and a passing control, the metrics are
compared with values worked out by hand, and every sample command shown in a
rag SKILL.md is run and its exit code compared with the documented one.
"""

import importlib.util
import json
import math
import random
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"

SCRIPTS = {
    "chunk_audit": SKILLS / "rag-chunking-audit" / "scripts" / "chunk_audit.py",
    "hybrid_search": SKILLS / "rag-hybrid-retrieval" / "scripts" / "hybrid_search.py",
    "retrieval_metrics": SKILLS / "rag-retrieval-eval" / "scripts" / "retrieval_metrics.py",
    "citation_check": SKILLS / "rag-grounded-answers" / "scripts" / "citation_check.py",
    "rag_triage": SKILLS / "rag-failure-triage" / "scripts" / "rag_triage.py",
}
RAG_SKILLS = (
    "rag-design-review",
    "rag-chunking-audit",
    "rag-hybrid-retrieval",
    "rag-retrieval-eval",
    "rag-grounded-answers",
    "rag-failure-triage",
)
# Sample commands that are documented to exit non-zero, keyed by a fragment of the command.
DOCUMENTED_EXIT = {
    "chunk_audit.py assets/chunks.jsonl": 1,
    "assets/answer_flawed.json": 1,
}


def load(name):
    sys.dont_write_bytecode = True   # keep __pycache__ out of the skill folders
    spec = importlib.util.spec_from_file_location("rag_" + name, SCRIPTS[name])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


chunk_audit = load("chunk_audit")
hybrid = load("hybrid_search")
metrics = load("retrieval_metrics")
citations = load("citation_check")
triage = load("rag_triage")


def run_cli(name, args, stdin=None, cwd=None):
    result = subprocess.run(
        [sys.executable, str(SCRIPTS[name]), *args],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=cwd,
        timeout=120,
    )
    return result.returncode, result.stdout, result.stderr


def ids(report):
    return [item["id"] for item in report["findings"]]


# --------------------------------------------------------------------------- chunk audit

SENTENCE = (
    "Full-time staff earn twenty days of paid leave per calendar year and the days "
    "accrue monthly from the first day of employment at the company."
)


def chunk(chunk_id="a", text=SENTENCE, doc_id="d", position=0, heading="Leave"):
    record = {"id": chunk_id, "text": text}
    if doc_id is not None:
        record["doc_id"] = doc_id
    if position is not None:
        record["position"] = position
    if heading is not None:
        record["heading"] = heading
    return record


def audit(chunks, **options):
    raw = "\n".join(json.dumps(item) for item in chunks)
    return chunk_audit.audit(chunk_audit.load_chunks(raw), **options)


class ChunkAuditTests(unittest.TestCase):
    def test_clean_chunk_has_no_findings(self):
        self.assertEqual(ids(audit([chunk()])), [])

    def test_size_distribution(self):
        chunks = [chunk(str(n), " ".join(["w"] * n) + ".", position=n) for n in range(1, 11)]
        words = audit(chunks, min_words=0, max_words=100, near_dup_threshold=1.0)["summary"]["words"]
        self.assertEqual(words, {"min": 1, "median": 5.5, "p90": 9, "max": 10})

    def test_tiny_chunk(self):
        self.assertIn("RAG-CHUNK-001", ids(audit([chunk(text="Too short.")])))
        self.assertNotIn("RAG-CHUNK-001", ids(audit([chunk(text="Too short.")], min_words=2)))

    def test_oversized_chunk(self):
        self.assertIn("RAG-CHUNK-002", ids(audit([chunk()], max_words=20)))
        self.assertNotIn("RAG-CHUNK-002", ids(audit([chunk()], max_words=25)))

    def test_mid_sentence_start(self):
        self.assertIn("RAG-CHUNK-003", ids(audit([chunk(text="and " + SENTENCE)])))
        self.assertNotIn("RAG-CHUNK-003", ids(audit([chunk()])))
        listed = "- " + SENTENCE[0].lower() + SENTENCE[1:]
        self.assertNotIn("RAG-CHUNK-003", ids(audit([chunk(text=listed)])))

    def test_unterminated_end(self):
        self.assertIn("RAG-CHUNK-004", ids(audit([chunk(text=SENTENCE.rstrip("."))])))
        self.assertNotIn("RAG-CHUNK-004", ids(audit([chunk()])))

    def test_unbalanced_code_fence(self):
        cut = SENTENCE + "\n\n```python\nprint('leave')"
        whole = cut + "\n```"
        report = audit([chunk(text=cut)])
        self.assertIn("RAG-CHUNK-005", ids(report))
        self.assertNotIn("RAG-CHUNK-004", ids(report))
        self.assertNotIn("RAG-CHUNK-005", ids(audit([chunk(text=whole)])))

    def test_table_rows_without_header(self):
        rows = "| Senior | 24 | 5 |\n| Lead | 26 | 5 |\n\n" + SENTENCE
        table = "| Grade | Days | Carry |\n|---|---|---|\n" + rows
        self.assertIn("RAG-CHUNK-006", ids(audit([chunk(text=rows)])))
        self.assertNotIn("RAG-CHUNK-006", ids(audit([chunk(text=table)])))

    # Regression tests for false positives and misses found on real Markdown documentation.

    def test_markup_at_the_start_is_not_a_mid_sentence_start(self):
        for start in ("`rate(v range-vector)` returns the per-second average. ", "<code>flag</code> turns it on. ",
                      "    indented_code(example) / 7\n\n"):
            with self.subTest(start=start):
                self.assertNotIn("RAG-CHUNK-003", ids(audit([chunk(text=start + SENTENCE)])))
        self.assertIn("RAG-CHUNK-003", ids(audit([chunk(text="*and* so on. " + SENTENCE)])))

    def test_labels_list_items_and_code_at_the_end_are_not_unterminated(self):
        for tail in ("\n\n*New in version 3*", "\n\n* the last item of a list", "\n\n    indented --code",
                     "\n\n`--enable-feature=example`", "\n\nThis sentence ends inside emphasis **here.**"):
            with self.subTest(tail=tail):
                self.assertNotIn("RAG-CHUNK-004", ids(audit([chunk(text=SENTENCE + tail)])))
        self.assertIn("RAG-CHUNK-004", ids(audit([chunk(text=SENTENCE + "\n\nThis one stops in the `middle`")])))

    def test_table_row_without_a_closing_pipe_does_not_split_the_table(self):
        table = ("| Name | Returns |\n|------|---------|\n| first | a row that forgot its closing pipe\n"
                 "| second | text |\n| third | text |\n\n" + SENTENCE)
        self.assertNotIn("RAG-CHUNK-006", ids(audit([chunk(text=table)])))

    def test_chunk_inside_a_code_block_opened_earlier_is_reported(self):
        # The middle chunk has no fence line at all, so on its own it looks fine.
        parts = [SENTENCE + "\n\n```yaml\nfirst: 1", "second: 2\nthird: 3\nfourth: 4", "fifth: 5\n```\n\n" + SENTENCE,
                 SENTENCE]
        report = audit([chunk(f"p{n}", text=text, position=n) for n, text in enumerate(parts)], min_words=1)
        flagged = {item["where"] for item in report["findings"] if item["id"] == "RAG-CHUNK-005"}
        self.assertEqual(flagged, {"p0", "p1", "p2"})
        middle = [item for item in report["findings"] if item["where"] == "p1"]
        self.assertIn("earlier chunk", middle[0]["message"])
        # Without document order there is nothing to carry over.
        loose = audit([chunk(f"p{n}", text=text, position=None) for n, text in enumerate(parts)], min_words=1)
        self.assertEqual({item["where"] for item in loose["findings"] if item["id"] == "RAG-CHUNK-005"}, {"p0", "p2"})

    def test_code_block_carryover_is_skipped_when_it_cannot_be_trusted(self):
        # Fences that do not pair up in the document: do not guess for later chunks.
        odd = [SENTENCE + "\n\n```yaml\nfirst: 1", "second: 2\nthird: 3", SENTENCE]
        report = audit([chunk(f"p{n}", text=text, position=n) for n, text in enumerate(odd)], min_words=1)
        self.assertEqual({item["where"] for item in report["findings"] if item["id"] == "RAG-CHUNK-005"}, {"p0"})
        # A sliding window that repeats the fence line: the plain per-chunk rule still applies.
        block = "```yaml\nkey: value\n```"
        sliding = [SENTENCE + "\n\n" + block, block + "\n\n" + SENTENCE]
        report = audit([chunk(f"p{n}", text=text, position=n) for n, text in enumerate(sliding)], max_overlap_ratio=1.0)
        self.assertNotIn("RAG-CHUNK-005", ids(report))
        # A block that ends one chunk and another that starts the next is not an overlap.
        touching = [SENTENCE + "\n\n```\none\n```", "```\ntwo", "three\n```\n\n" + SENTENCE]
        report = audit([chunk(f"p{n}", text=text, position=n) for n, text in enumerate(touching)], min_words=1)
        self.assertEqual({item["where"] for item in report["findings"] if item["id"] == "RAG-CHUNK-005"}, {"p1", "p2"})

    def test_exact_duplicates_use_normalized_text(self):
        shouted = SENTENCE.upper().replace(" ", "  ")
        report = audit([chunk("a"), chunk("b", text=shouted, position=None)])
        self.assertIn("RAG-CHUNK-007", ids(report))
        self.assertNotIn("RAG-CHUNK-008", ids(report))
        other = audit([chunk("a"), chunk("b", text="A completely different sentence about travel expenses and how receipts are filed each month by staff.", position=None)])
        self.assertNotIn("RAG-CHUNK-007", ids(other))

    def test_near_duplicates_and_threshold(self):
        almost = SENTENCE.replace("company", "firm")
        pair = [chunk("a"), chunk("b", text=almost, position=None)]
        self.assertIn("RAG-CHUNK-008", ids(audit(pair, near_dup_threshold=0.8)))
        self.assertNotIn("RAG-CHUNK-008", ids(audit(pair, near_dup_threshold=0.99)))

    def test_jaccard_by_hand(self):
        left = chunk_audit.shingles("a b c d".split(), 2)   # ab bc cd
        right = chunk_audit.shingles("a b c e".split(), 2)  # ab bc ce
        self.assertAlmostEqual(chunk_audit.jaccard(left, right), 2 / 4)

    def test_near_duplicate_check_is_skipped_above_limit(self):
        report = audit([chunk("a"), chunk("b", text=SENTENCE.replace("company", "firm"), position=1)], near_dup_max_chunks=1)
        skipped = [item for item in report["findings"] if item["id"] == "RAG-CHUNK-008"]
        self.assertEqual([item["severity"] for item in skipped], ["info"])
        self.assertFalse(report["summary"]["near_duplicates_checked"])

    def test_missing_context(self):
        orphan = audit([chunk(doc_id=None, position=None, heading=None)])
        self.assertEqual([(i["id"], i["severity"]) for i in orphan["findings"]], [("RAG-CHUNK-009", "medium")])
        no_heading = audit([chunk(heading=None)])
        self.assertEqual([(i["id"], i["severity"]) for i in no_heading["findings"]], [("RAG-CHUNK-009", "low")])
        inline = audit([chunk(heading=None, text="## Leave\n\n" + SENTENCE)])
        self.assertNotIn("RAG-CHUNK-009", ids(inline))

    def test_adjacent_overlap(self):
        first = "Alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon."
        tail = "omicron pi rho sigma tau upsilon."
        second = tail + " Phi chi psi omega one two three four five six seven eight nine ten eleven twelve thirteen fourteen."
        report = audit([chunk("a", first, position=0), chunk("b", second, position=1)])
        self.assertEqual(report["summary"]["adjacent_overlap"], {"pairs": 1, "pairs_with_overlap": 1, "median_words": 6, "max_words": 6})
        self.assertNotIn("RAG-CHUNK-010", ids(report))
        heavy = audit([chunk("a", first, position=0), chunk("b", first + " Extra words follow here.", position=1)], near_dup_threshold=1.0)
        self.assertIn("RAG-CHUNK-010", ids(heavy))
        apart = audit([chunk("a", first, position=0), chunk("b", second, doc_id="other", position=1)])
        self.assertEqual(apart["summary"]["adjacent_overlap"]["pairs"], 0)

    def test_cli_exit_codes(self):
        clean = json.dumps(chunk())
        code, out, _ = run_cli("chunk_audit", ["-"], stdin=clean)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["findings"], [])
        code, out, _ = run_cli("chunk_audit", ["-"], stdin=json.dumps(chunk(text=SENTENCE + "\n```")))
        self.assertEqual(code, 1)
        code, _, _ = run_cli("chunk_audit", ["-", "--fail-on", "low"], stdin=json.dumps(chunk(heading=None)))
        self.assertEqual(code, 1)
        code, _, _ = run_cli("chunk_audit", ["-"], stdin=json.dumps(chunk(heading=None)))
        self.assertEqual(code, 0)

    def test_cli_unusable_input(self):
        for bad in ("not json", "", json.dumps({"id": "a"}), json.dumps(chunk()) + "\n" + json.dumps(chunk())):
            code, out, _ = run_cli("chunk_audit", ["-"], stdin=bad)
            self.assertEqual(code, 2, bad)
            self.assertIn("error", json.loads(out))
        code, _, _ = run_cli("chunk_audit", ["no-such-file.jsonl"])
        self.assertEqual(code, 2)


# --------------------------------------------------------------------------- hybrid search

class HybridSearchTests(unittest.TestCase):
    DOCS = [("d1", "apple banana"), ("d2", "apple apple cherry"), ("d3", "durian")]

    def test_bm25_scores_by_hand(self):
        index = hybrid.BM25Index(self.DOCS, k1=1.2, b=0.75)
        self.assertAlmostEqual(index.avg_len, 2.0)
        idf_apple = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))            # ln 1.6
        self.assertAlmostEqual(index.idf("apple"), idf_apple)
        # d1: tf 1, length 2 = avgdl -> idf * 1 * 2.2 / (1 + 1.2)
        self.assertAlmostEqual(index.score("apple", 0), idf_apple * 2.2 / 2.2)
        # d2: tf 2, length 3 -> norm = 1.2 * (0.25 + 0.75 * 1.5) = 1.65
        self.assertAlmostEqual(index.score("apple", 1), idf_apple * 2 * 2.2 / (2 + 1.65))
        self.assertAlmostEqual(index.score("apple", 1), 0.566580, places=5)
        # d3: tf 1, length 1 -> norm = 1.2 * (0.25 + 0.375) = 0.75
        self.assertAlmostEqual(index.score("durian", 2), math.log(1 + 2.5 / 1.5) * 2.2 / 1.75)
        self.assertEqual([hit["id"] for hit in index.search("apple")], ["d2", "d1"])

    def test_bm25_idf_is_non_negative_for_common_terms(self):
        index = hybrid.BM25Index([("a", "the cat"), ("b", "the dog"), ("c", "the bird")])
        classic = math.log((3 - 3 + 0.5) / (3 + 0.5))
        self.assertLess(classic, 0)
        self.assertAlmostEqual(index.idf("the"), math.log(1 + 0.5 / 3.5))
        self.assertGreater(index.idf("the"), 0)

    def test_bm25_omits_documents_without_a_match_and_breaks_ties_by_id(self):
        index = hybrid.BM25Index([("b", "red fox"), ("a", "red fox"), ("c", "blue whale")])
        self.assertEqual([hit["id"] for hit in index.search("red")], ["a", "b"])
        self.assertEqual(index.search("green"), [])

    def test_bm25_b_zero_disables_length_normalization(self):
        docs = [("short", "kiwi"), ("long", "kiwi lemon mango melon")]
        flat = hybrid.BM25Index(docs, b=0.0)
        self.assertAlmostEqual(flat.score("kiwi", 0), flat.score("kiwi", 1))
        normalized = hybrid.BM25Index(docs, b=0.75)
        self.assertGreater(normalized.score("kiwi", 0), normalized.score("kiwi", 1))

    def test_bm25_search_walks_postings_and_matches_exhaustive_scoring(self):
        # search() uses an inverted index (needed for corpora of thousands of
        # documents); score() is the plain formula. They must agree exactly.
        rng = random.Random(7)
        vocabulary = [f"w{number}" for number in range(40)] + ["e-4012", "config.yaml"]
        docs = [(f"d{number:03d}", " ".join(rng.choice(vocabulary) for _ in range(rng.randint(1, 30))))
                for number in range(200)]
        index = hybrid.BM25Index(docs)
        for query in ("w1 w2 w3", "w7 w7 config.yaml", "e-4012 4012 yaml", "absent"):
            expected = sorted(((doc_id, index.score(query, position)) for position, (doc_id, _) in enumerate(docs)),
                              key=lambda item: (-round(item[1], 12), item[0]))
            expected = [{"id": doc_id, "score": round(value, 6)} for doc_id, value in expected if value > 0.0]
            self.assertEqual(index.search(query, k=200), expected)
            self.assertEqual(index.search(query, k=5), expected[:5])

    def test_bm25_reads_beir_layout_unconverted(self):
        # A public benchmark ships {"_id", "title", "text"} documents and {"_id", "text"} queries.
        with tempfile.TemporaryDirectory() as folder:
            corpus, queries = Path(folder) / "corpus.jsonl", Path(folder) / "queries.jsonl"
            corpus.write_text("\n".join(json.dumps(row) for row in [
                {"_id": "7", "title": "Pump maintenance", "text": "Grease the bearing twice a year.", "metadata": {}},
                {"_id": "8", "title": "", "text": "The warranty covers the motor."},
                {"id": "plain", "title": "pump pump pump", "text": "This record uses the native layout."}]))
            queries.write_text(json.dumps({"_id": "q1", "text": "pump bearing", "metadata": {}}) + "\n")
            code, out, _ = run_cli("hybrid_search", ["bm25", "--corpus", str(corpus), "--queries", str(queries)])
            self.assertEqual(code, 0, out)
            # The BEIR title is searchable; a "title" next to a native "id" is still ignored.
            self.assertEqual([hit["id"] for hit in json.loads(out)["run"]["q1"]], ["7"])

    def test_tokenizer_keeps_identifiers_and_their_parts(self):
        self.assertEqual(hybrid.tokenize("Error E-4012 in config.yaml"), ["error", "e-4012", "e", "4012", "in", "config.yaml", "config", "yaml"])

    def test_rrf_by_hand(self):
        fused = hybrid.rrf([["a", "b"], ["b", "c"]], k=60)
        self.assertEqual([item["id"] for item in fused], ["b", "a", "c"])
        self.assertAlmostEqual(fused[0]["score"], 1 / 62 + 1 / 61, places=6)
        self.assertAlmostEqual(fused[1]["score"], 1 / 61, places=6)
        self.assertAlmostEqual(fused[2]["score"], 1 / 62, places=6)
        self.assertEqual(fused[0]["contributions"], {
            "run_1": {"rank": 2, "score": round(1 / 62, 6)},
            "run_2": {"rank": 1, "score": round(1 / 61, 6)},
        })
        self.assertEqual(list(fused[1]["contributions"]), ["run_1"])

    def test_rrf_weights_k_ties_and_top(self):
        weighted = hybrid.rrf([["a", "b"], ["b", "c"]], k=60, weights=[2.0, 1.0])
        self.assertAlmostEqual(weighted[0]["score"], 2 / 62 + 1 / 61, places=6)
        self.assertAlmostEqual(weighted[1]["score"], 2 / 61, places=6)
        reversed_weights = hybrid.rrf([["a"], ["b"]], k=60, weights=[1.0, 3.0])
        self.assertEqual([item["id"] for item in reversed_weights], ["b", "a"])
        ranks_from_one = hybrid.rrf([["a", "b"]], k=0)
        self.assertEqual([item["score"] for item in ranks_from_one], [1.0, 0.5])
        tie = hybrid.rrf([["z"], ["a"]], k=60)
        self.assertEqual([item["id"] for item in tie], ["a", "z"])
        self.assertEqual(len(hybrid.rrf([["a", "b", "c"], ["c", "d"]], top=2)), 2)

    def test_cli_bm25_and_fuse(self):
        corpus = SKILLS / "rag-hybrid-retrieval" / "assets"
        code, out, _ = run_cli("hybrid_search", ["bm25", "--corpus", str(corpus / "corpus.jsonl"), "--queries", str(corpus / "queries.jsonl")])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), json.loads((corpus / "bm25_run.json").read_text(encoding="utf-8")))
        code, out, _ = run_cli("hybrid_search", ["fuse", "assets/bm25_run.json", "assets/dense_run.json", "--top", "5"], cwd=corpus.parent)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), json.loads((corpus / "fused_run.json").read_text(encoding="utf-8")))

    def test_cli_unusable_input(self):
        assets = SKILLS / "rag-hybrid-retrieval" / "assets"
        code, out, _ = run_cli("hybrid_search", ["bm25", "--corpus", "-", "--queries", str(assets / "queries.jsonl")], stdin="oops")
        self.assertEqual(code, 2)
        self.assertIn("error", json.loads(out))
        code, _, _ = run_cli("hybrid_search", ["fuse", str(assets / "bm25_run.json")])
        self.assertEqual(code, 2)
        code, _, _ = run_cli("hybrid_search", ["fuse", str(assets / "bm25_run.json"), str(assets / "dense_run.json"), "--weights", "1"])
        self.assertEqual(code, 2)
        code, _, _ = run_cli("hybrid_search", ["fuse", str(assets / "bm25_run.json"), "-"], stdin=json.dumps({"run": {"q": [{"id": "a"}, {"id": "a"}]}}))
        self.assertEqual(code, 2)

    def test_sample_shows_what_the_skill_says(self):
        assets = SKILLS / "rag-hybrid-retrieval" / "assets"
        qrels = metrics.load_qrels(json.loads((assets / "qrels.json").read_text(encoding="utf-8")))
        runs = {
            name: metrics.load_run(json.loads((assets / f"{name}_run.json").read_text(encoding="utf-8")))
            for name in ("bm25", "dense", "fused")
        }
        self.assertEqual(runs["bm25"]["q1"][0], "c03")           # exact identifier: BM25 first
        self.assertEqual(runs["dense"]["q1"].index("c03"), 3)    # stand-in: fourth
        self.assertEqual(runs["fused"]["q1"].index("c03"), 1)    # fused: second
        self.assertNotIn("c07", runs["bm25"]["q2"])              # paraphrase: BM25 misses
        self.assertEqual(runs["dense"]["q2"][0], "c07")
        self.assertEqual(runs["fused"]["q2"].index("c07"), 2)
        recall = {}
        for name, run in runs.items():
            scores, _, _ = metrics.per_query_scores(qrels, run, [3])
            recall[name] = {qid: row["recall@3"] for qid, row in scores.items()}
        for qid in recall["fused"]:
            self.assertGreaterEqual(recall["fused"][qid], recall["bm25"][qid], qid)
            self.assertGreaterEqual(recall["fused"][qid], recall["dense"][qid], qid)
        mean = {name: sum(values.values()) / len(values) for name, values in recall.items()}
        self.assertAlmostEqual(mean["bm25"], 0.7)
        self.assertAlmostEqual(mean["dense"], 0.8)
        self.assertAlmostEqual(mean["fused"], 1.0)
        dense = json.loads((assets / "dense_run.json").read_text(encoding="utf-8"))
        self.assertIn("Hand-made stand-in", dense["note"])


# --------------------------------------------------------------------------- retrieval metrics

class RetrievalMetricsTests(unittest.TestCase):
    QRELS = {"q": {"a": 2, "b": 1}}
    RUN = {"q": ["x", "a", "b"]}

    def test_metrics_by_hand(self):
        at3 = metrics.score_query(self.QRELS["q"], self.RUN["q"], 3)
        self.assertAlmostEqual(at3["recall"], 1.0)
        self.assertAlmostEqual(at3["hit"], 1.0)
        self.assertAlmostEqual(at3["precision"], 2 / 3)
        self.assertAlmostEqual(at3["mrr"], 1 / 2)
        dcg = 0 / math.log2(2) + 2 / math.log2(3) + 1 / math.log2(4)
        ideal = 2 / math.log2(2) + 1 / math.log2(3)
        self.assertAlmostEqual(at3["ndcg"], dcg / ideal)
        self.assertAlmostEqual(at3["ndcg"], 0.669672, places=5)   # 1.761860 / 2.630930

        at2 = metrics.score_query(self.QRELS["q"], self.RUN["q"], 2)
        self.assertAlmostEqual(at2["recall"], 0.5)
        self.assertAlmostEqual(at2["precision"], 0.5)
        self.assertAlmostEqual(at2["ndcg"], (2 / math.log2(3)) / ideal)

        at1 = metrics.score_query(self.QRELS["q"], self.RUN["q"], 1)
        self.assertEqual(at1, {"recall": 0.0, "hit": 0.0, "precision": 0.0, "mrr": 0.0, "ndcg": 0.0})

    def test_perfect_and_empty_rankings(self):
        perfect = metrics.score_query(self.QRELS["q"], ["a", "b", "x"], 3)
        self.assertAlmostEqual(perfect["ndcg"], 1.0)
        self.assertAlmostEqual(perfect["mrr"], 1.0)
        swapped = metrics.score_query(self.QRELS["q"], ["b", "a", "x"], 3)
        self.assertLess(swapped["ndcg"], 1.0)                  # graded order matters
        self.assertAlmostEqual(swapped["recall"], 1.0)
        self.assertEqual(metrics.score_query(self.QRELS["q"], [], 3)["ndcg"], 0.0)

    def test_precision_uses_k_even_for_short_lists(self):
        self.assertAlmostEqual(metrics.score_query({"a": 1}, ["a"], 10)["precision"], 0.1)

    def test_missing_and_unlabeled_queries(self):
        qrels = metrics.load_qrels({"q1": {"a": 1}, "q2": {"b": 1}, "q3": {}, "q4": {"c": 0}})
        report = metrics.evaluate(qrels, {"q1": ["a"], "extra": ["z"]}, [1], resamples=200, seed=0)
        self.assertEqual(report["queries"]["scored"], 2)
        self.assertEqual(report["queries"]["missing_from_run"], ["q2"])
        self.assertEqual(report["queries"]["no_relevant_documents"], ["q3", "q4"])
        self.assertEqual(report["queries"]["in_run_but_not_in_qrels"], ["extra"])
        self.assertAlmostEqual(report["metrics"]["recall@1"]["mean"], 0.5)   # q2 counted as zero

    def test_bootstrap_is_seeded_and_bounded(self):
        qrels = metrics.load_qrels({f"q{i}": {"a": 1} for i in range(12)})
        run = {f"q{i}": (["a"] if i % 3 else ["x"]) for i in range(12)}
        first = metrics.evaluate(qrels, run, [1], resamples=500, seed=7)
        again = metrics.evaluate(qrels, run, [1], resamples=500, seed=7)
        other = metrics.evaluate(qrels, run, [1], resamples=500, seed=8)
        self.assertEqual(first, again)
        self.assertNotEqual(first["metrics"]["hit@1"]["ci95"], other["metrics"]["hit@1"]["ci95"])
        low, high = first["metrics"]["hit@1"]["ci95"]
        mean = first["metrics"]["hit@1"]["mean"]
        self.assertAlmostEqual(mean, 8 / 12, places=6)
        self.assertTrue(0.0 <= low < mean < high <= 1.0)
        constant = metrics.evaluate(qrels, {f"q{i}": ["a"] for i in range(12)}, [1], resamples=100)
        self.assertEqual(constant["metrics"]["hit@1"]["ci95"], [1.0, 1.0])
        self.assertTrue(any("Only 12 scored queries" in note for note in first["notes"]))

    def test_per_query_flag(self):
        qrels = metrics.load_qrels(self.QRELS)
        self.assertNotIn("per_query", metrics.evaluate(qrels, self.RUN, [3], resamples=10))
        report = metrics.evaluate(qrels, self.RUN, [3], resamples=10, per_query=True)
        self.assertAlmostEqual(report["per_query"]["q"]["mrr@3"], 0.5)

    def test_paired_comparison(self):
        qrels = metrics.load_qrels({f"q{i}": {"a": 1} for i in range(20)})
        miss = {f"q{i}": ["x", "a"] for i in range(20)}
        hit = {f"q{i}": ["a", "x"] for i in range(20)}
        better = metrics.compare(qrels, miss, hit, "mrr@10", resamples=300, seed=0)
        self.assertAlmostEqual(better["mean_difference"], 0.5)
        self.assertEqual(better["ci95"], [0.5, 0.5])
        self.assertTrue(better["interval_excludes_zero"])
        self.assertEqual((better["other_better"], better["other_worse"], better["ties"]), (20, 0, 0))
        same = metrics.compare(qrels, miss, miss, "mrr@10", resamples=300, seed=0)
        self.assertEqual(same["mean_difference"], 0.0)
        self.assertFalse(same["interval_excludes_zero"])
        worse = metrics.compare(qrels, hit, miss, "mrr@10", resamples=300, seed=0)
        self.assertAlmostEqual(worse["mean_difference"], -0.5)
        self.assertTrue(worse["interval_excludes_zero"])
        mixed = {f"q{i}": (["a", "x"] if i < 10 else ["x", "y", "a"]) for i in range(20)}
        unclear = metrics.compare(qrels, miss, mixed, "mrr@10", resamples=300, seed=0)
        self.assertFalse(unclear["interval_excludes_zero"])    # +0.5 on ten queries, -1/6 on ten

    def test_sample_numbers_quoted_in_the_skill(self):
        skill = SKILLS / "rag-retrieval-eval"
        code, out, _ = run_cli(
            "retrieval_metrics",
            ["--qrels", "assets/qrels.json", "--run", "assets/bm25_run.json", "--k", "1,3,5",
             "--compare", "assets/fused_run.json", "--metric", "recall@3"],
            cwd=skill,
        )
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["queries"]["scored"], 5)
        self.assertEqual(report["queries"]["no_relevant_documents"], ["q5"])
        self.assertEqual(report["compare"]["mean_difference"], 0.3)
        self.assertEqual(report["compare"]["ci95"], [0.0, 0.7])
        self.assertFalse(report["compare"]["interval_excludes_zero"])
        self.assertTrue(report["notes"])
        hybrid_assets = SKILLS / "rag-hybrid-retrieval" / "assets"
        for name in ("qrels.json", "bm25_run.json", "fused_run.json"):
            self.assertEqual((skill / "assets" / name).read_bytes(), (hybrid_assets / name).read_bytes(), name)

    def test_qrels_text_files_from_public_benchmarks(self):
        run = json.dumps({"run": {"q1": [{"id": "d2"}, {"id": "d1"}], "q2": [{"id": "d9"}]}})
        expected = {"q1": {"d1": 2}, "q2": {"d3": 1}}
        beir = "query-id\tcorpus-id\tscore\nq1\td1\t2\nq1\td2\t0\nq2\td3\t1\n"
        trec = "q1 0 d1 2\nq1 0 d2 -1\nq2 Q0 d3 1\n"
        self.assertEqual(metrics.load_qrels(metrics.parse_qrels_table(beir, "qrels")), expected)
        self.assertEqual(metrics.load_qrels(metrics.parse_qrels_table(trec, "qrels")), expected)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.tsv"
            path.write_text(beir)
            code, out, _ = run_cli("retrieval_metrics", ["--qrels", str(path), "--run", "-", "--k", "1,2"], stdin=run)
            self.assertEqual(code, 0, out)
            report = json.loads(out)
            self.assertEqual(report["queries"]["scored"], 2)
            self.assertEqual(report["metrics"]["recall@2"]["mean"], 0.5)
            for broken in ("q1\td1\n", "query-id\tcorpus-id\tscore\nq1\td1\thigh\n"):
                path.write_text(broken)
                code, out, _ = run_cli("retrieval_metrics", ["--qrels", str(path), "--run", "-"], stdin=run)
                self.assertEqual(code, 2, broken)
                self.assertIn("error", json.loads(out))

    def test_cli_unusable_input(self):
        assets = SKILLS / "rag-retrieval-eval" / "assets"
        qrels, run = str(assets / "qrels.json"), str(assets / "bm25_run.json")
        cases = [
            (["--qrels", qrels, "--run", "-"], "not json"),
            (["--qrels", qrels, "--run", "-"], json.dumps({"q1": []})),
            (["--qrels", qrels, "--run", run, "--k", "0"], None),
            (["--qrels", qrels, "--run", run, "--compare", run, "--metric", "accuracy@3"], None),
            (["--qrels", "-", "--run", run], json.dumps({"q1": {"c1": -1}})),
            (["--qrels", "-", "--run", run], json.dumps({"q1": {}})),
        ]
        for args, stdin in cases:
            code, out, _ = run_cli("retrieval_metrics", args, stdin=stdin)
            self.assertEqual(code, 2, args)
            self.assertIn("error", json.loads(out))


# --------------------------------------------------------------------------- citation check

CONTEXT = {
    "c1": "The Model T pump runs at 1,200 rpm and weighs 14 kg. Service it every 6 months.",
    "c2": "The warranty does not cover damage caused by frost.",
}


def cite(chunk_id, quote):
    return {"chunk_id": chunk_id, "quote": quote}


def claim(text, *found):
    return {"text": text, "citations": list(found)}


def check(claims, abstained=False, context=None):
    return citations.check(abstained, claims, CONTEXT if context is None else context)


class CitationCheckTests(unittest.TestCase):
    GOOD = claim("The pump weighs 14 kg.", cite("c1", "runs at 1,200 rpm and weighs 14 kg"))

    def severities(self, report):
        return {item["id"]: item["severity"] for item in report["findings"]}

    def test_good_answer_has_only_info(self):
        report = check([self.GOOD])
        self.assertEqual(self.severities(report), {"RAG-CITE-006": "info"})
        self.assertEqual(report["summary"]["quotes_verified"], 1)

    def test_unknown_chunk(self):
        report = check([claim("Frost is excluded.", cite("c9", "does not cover damage"))])
        self.assertEqual(self.severities(report)["RAG-CITE-001"], "high")
        self.assertNotIn("RAG-CITE-001", ids(check([claim("Frost is excluded.", cite("c2", "does not cover damage"))])))

    def test_quote_must_be_in_the_cited_chunk(self):
        wrong_chunk = check([claim("Frost is excluded.", cite("c1", "does not cover damage caused by frost"))])
        self.assertEqual(self.severities(wrong_chunk)["RAG-CITE-002"], "high")
        paraphrased = check([claim("Frost is excluded.", cite("c2", "frost damage is not covered"))])
        self.assertIn("RAG-CITE-002", ids(paraphrased))
        missing = check([claim("Frost is excluded.", {"chunk_id": "c2"})])
        self.assertIn("RAG-CITE-002", ids(missing))

    def test_quote_matching_ignores_case_and_whitespace_only(self):
        loose = check([claim("Frost is excluded.", cite("c2", "The  WARRANTY does\nnot cover damage"))])
        self.assertNotIn("RAG-CITE-002", ids(loose))
        punctuation = check([claim("Frost is excluded.", cite("c2", "The warranty, does not cover damage"))])
        self.assertIn("RAG-CITE-002", ids(punctuation))

    def test_quote_matching_folds_typographic_characters(self):
        # Regression from real abstracts: a faithful copy typed with plain
        # quotes, hyphens and spaces must still match text that uses curly
        # quotes, an en dash, a minus sign or a non-breaking space.
        context = {"c1": "During cold\u2010induced \u2018browning\u2019 the risk fell (ARD, \u22125.7%; range 3\u20134)"
                         " in 1\u00a0200 \ufb01rst cases."}
        plain = "cold-induced 'browning' the risk fell (ARD, -5.7%; range 3-4) in 1 200 first cases"
        self.assertNotIn("RAG-CITE-002", ids(check([claim("Risk fell.", cite("c1", plain))], context=context)))
        verbatim = context["c1"][7:60]
        self.assertNotIn("RAG-CITE-002", ids(check([claim("Risk fell.", cite("c1", verbatim))], context=context)))
        changed = plain.replace("fell", "rose")
        self.assertIn("RAG-CITE-002", ids(check([claim("Risk fell.", cite("c1", changed))], context=context)))

    def test_claim_without_citation(self):
        report = check([self.GOOD, claim("Everyone likes this pump.")])
        self.assertEqual(self.severities(report)["RAG-CITE-003"], "high")
        self.assertNotIn("RAG-CITE-003", ids(check([self.GOOD])))

    def test_number_not_in_cited_chunks(self):
        wrong = check([claim("The pump weighs 41 kg.", cite("c1", "runs at 1,200 rpm and weighs 14 kg"))])
        self.assertEqual(self.severities(wrong)["RAG-CITE-004"], "medium")
        self.assertIn("41", wrong["findings"][0]["message"])
        separators = check([claim("The pump runs at 1200 rpm.", cite("c1", "runs at 1,200 rpm and weighs 14 kg"))])
        self.assertNotIn("RAG-CITE-004", ids(separators))
        elsewhere = check([claim("Service is due every 6 months.", cite("c2", "does not cover damage"))])
        self.assertIn("RAG-CITE-004", ids(elsewhere))   # 6 is in c1, which this claim does not cite

    def test_short_quote(self):
        short = check([claim("The pump is heavy.", cite("c1", "14 kg"))])
        self.assertEqual(self.severities(short)["RAG-CITE-005"], "low")
        self.assertNotIn("RAG-CITE-005", ids(check([claim("The pump is heavy.", cite("c1", "weighs 14 kg"))])))

    def test_uncited_context_is_info(self):
        report = check([self.GOOD])
        self.assertEqual([item["where"] for item in report["findings"] if item["id"] == "RAG-CITE-006"], ["c2"])
        both = check([self.GOOD, claim("Frost is excluded.", cite("c2", "does not cover damage"))])
        self.assertNotIn("RAG-CITE-006", ids(both))

    def test_abstention(self):
        proper = check([], abstained=True)
        self.assertEqual(set(self.severities(proper).values()), {"info"})
        self.assertEqual(self.severities(check([self.GOOD], abstained=True))["RAG-CITE-007"], "high")
        self.assertEqual(self.severities(check([], abstained=False))["RAG-CITE-007"], "high")

    def test_cli_exit_codes(self):
        assets = SKILLS / "rag-grounded-answers" / "assets"
        context = str(assets / "context.json")
        expected = {"answer.json": 0, "answer_flawed.json": 1, "answer_abstain.json": 0}
        for name, wanted in expected.items():
            code, out, _ = run_cli("citation_check", ["--answer", str(assets / name), "--context", context])
            self.assertEqual(code, wanted, name)
            json.loads(out)
        code, _, _ = run_cli("citation_check", ["--answer", str(assets / "answer.json"), "--context", context, "--fail-on", "info"])
        self.assertEqual(code, 1)
        answer = {"abstained": False, "claims": [claim("The pump is heavy.", cite("w1", "24 months"))]}
        code, _, _ = run_cli("citation_check", ["--answer", "-", "--context", context], stdin=json.dumps(answer))
        self.assertEqual(code, 0)   # a short quote is low, below the default threshold
        code, _, _ = run_cli("citation_check", ["--answer", "-", "--context", context, "--fail-on", "low"], stdin=json.dumps(answer))
        self.assertEqual(code, 1)

    def test_sample_counts_quoted_in_the_skill(self):
        assets = SKILLS / "rag-grounded-answers" / "assets"
        code, out, _ = run_cli("citation_check", ["--answer", str(assets / "answer_flawed.json"), "--context", str(assets / "context.json")])
        report = json.loads(out)
        self.assertEqual(report["summary"]["findings_by_severity"], {"high": 3, "medium": 1, "low": 1, "info": 0})
        self.assertEqual(sorted(ids(report)), ["RAG-CITE-001", "RAG-CITE-002", "RAG-CITE-003", "RAG-CITE-004", "RAG-CITE-005"])

    def test_cli_unusable_input(self):
        context = str(SKILLS / "rag-grounded-answers" / "assets" / "context.json")
        for bad in ("nope", json.dumps([]), json.dumps({"abstained": "no", "claims": []}), json.dumps({"claims": [{"citations": []}]})):
            code, out, _ = run_cli("citation_check", ["--answer", "-", "--context", context], stdin=bad)
            self.assertEqual(code, 2, bad)
            self.assertIn("error", json.loads(out))
        duplicate = json.dumps({"chunks": [{"id": "a", "text": "x"}, {"id": "a", "text": "y"}]})
        code, _, _ = run_cli("citation_check", ["--answer", str(SKILLS / "rag-grounded-answers" / "assets" / "answer.json"), "--context", "-"], stdin=duplicate)
        self.assertEqual(code, 2)


# --------------------------------------------------------------------------- triage

def record(qid="q", gold=("g",), in_index=True, retrieved=("g", "x"), context=("g", "x"), correct=True, abstained=False):
    return {
        "qid": qid,
        "gold_ids": list(gold),
        "gold_in_index": in_index,
        "retrieved_ids": list(retrieved),
        "context_ids": list(context),
        "answer_correct": correct,
        "abstained": abstained,
    }


def stage(**fields):
    return triage.classify(record(**fields))["stage"]


class TriageTests(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(stage(), "ok")

    def test_missing_content(self):
        self.assertEqual(stage(in_index=False, retrieved=("x",), context=("x",), correct=False), "missing-content")
        self.assertNotEqual(stage(in_index=True, retrieved=("x",), context=("x",), correct=False), "missing-content")

    def test_not_retrieved(self):
        self.assertEqual(stage(retrieved=("x", "y"), context=("x",), correct=False), "not-retrieved")
        self.assertNotEqual(stage(retrieved=("x", "g"), context=("x",), correct=False), "not-retrieved")

    def test_dropped_before_context(self):
        self.assertEqual(stage(retrieved=("x", "y", "g"), context=("x", "y"), correct=False), "dropped-before-context")
        self.assertNotEqual(stage(retrieved=("x", "y", "g"), context=("x", "g"), correct=False), "dropped-before-context")

    def test_not_used(self):
        self.assertEqual(stage(correct=False), "not-used")
        self.assertEqual(stage(correct=True), "ok")

    def test_wrong_abstain(self):
        self.assertEqual(stage(correct=False, abstained=True), "wrong-abstain")
        self.assertEqual(stage(retrieved=("x",), context=("x",), correct=False, abstained=True), "not-retrieved")

    def test_answered_without_evidence(self):
        self.assertEqual(stage(gold=(), in_index=False, retrieved=("x",), context=("x",), correct=False), "answered-without-evidence")
        self.assertEqual(stage(gold=(), in_index=False, retrieved=("x",), context=("x",), correct=False, abstained=True), "ok")

    def test_rank_and_position(self):
        result = triage.classify(record(retrieved=("a", "b", "g"), context=("a", "b", "c", "g", "d", "e"), correct=False))
        self.assertEqual(result["first_gold_rank"], 3)
        self.assertEqual(result["gold_context_position"], 4)
        self.assertEqual(result["gold_context_third"], "middle")
        absent = triage.classify(record(retrieved=("a",), context=("a",), correct=False))
        self.assertIsNone(absent["first_gold_rank"])
        self.assertIsNone(absent["gold_context_third"])

    def test_context_thirds(self):
        self.assertEqual([triage.context_third(i, 6) for i in range(6)], ["first", "first", "middle", "middle", "last", "last"])
        self.assertEqual([triage.context_third(i, 3) for i in range(3)], ["first", "middle", "last"])
        self.assertEqual([triage.context_third(i, 2) for i in range(2)], ["first", "last"])
        self.assertEqual(triage.context_third(0, 1), "only")

    def test_require_all_gold(self):
        partial = record(gold=("g", "h"), retrieved=("g", "x"), context=("g", "x"), correct=False)
        self.assertEqual(triage.classify(partial)["stage"], "not-used")
        self.assertEqual(triage.classify(partial, require_all=True)["stage"], "not-retrieved")

    def test_correct_without_gold_is_flagged(self):
        lucky = triage.classify(record(retrieved=("x",), context=("x",), correct=True))
        self.assertEqual(lucky["stage"], "not-retrieved")
        self.assertTrue(lucky["correct_without_gold_in_context"])
        self.assertFalse(triage.classify(record())["correct_without_gold_in_context"])

    def test_label_warnings(self):
        odd = triage.classify(record(in_index=False))
        self.assertEqual(odd["stage"], "missing-content")
        self.assertTrue(odd["warnings"])
        self.assertNotIn("warnings", triage.classify(record()))

    def test_aggregate_names_the_largest_bucket(self):
        records = [
            record("a"),
            record("b", correct=False),
            record("c", retrieved=("x",), context=("x",), correct=False),
            record("d", retrieved=("y",), context=("y",), correct=False),
        ]
        summary = triage.triage(records)["summary"]
        self.assertEqual(summary["work_first"], "not-retrieved")
        self.assertEqual(summary["stages"]["not-retrieved"], {"count": 2, "share": 0.5})
        self.assertEqual(summary["stages"]["ok"]["count"], 1)
        self.assertEqual(summary["not_used_by_context_third"]["first"], 1)
        clean = triage.triage([record("a"), record("b")])["summary"]
        self.assertIsNone(clean["work_first"])
        tie = triage.triage([record("a", correct=False), record("b", retrieved=("x",), context=("x",), correct=False)])["summary"]
        self.assertEqual(tie["work_first"], "not-retrieved")   # ties go to the earlier pipeline stage

    def test_sample_numbers_quoted_in_the_skill(self):
        code, out, _ = run_cli("rag_triage", ["assets/queries.jsonl"], cwd=SKILLS / "rag-failure-triage")
        self.assertEqual(code, 0)
        report = json.loads(out)
        summary = report["summary"]
        self.assertEqual(summary["queries"], 12)
        self.assertEqual({name: value["count"] for name, value in summary["stages"].items()}, {
            "missing-content": 1, "not-retrieved": 3, "dropped-before-context": 1, "not-used": 2,
            "wrong-abstain": 1, "answered-without-evidence": 1, "ok": 3,
        })
        self.assertEqual(summary["work_first"], "not-retrieved")
        self.assertEqual(summary["work_first_reason"], "3 of 9 failures are not-retrieved")
        t10 = next(item for item in report["queries"] if item["qid"] == "t10")
        self.assertEqual((t10["stage"], t10["correct_without_gold_in_context"]), ("not-retrieved", True))

    def test_cli_unusable_input(self):
        broken = record()
        del broken["retrieved_ids"]
        not_bool = record()
        not_bool["abstained"] = "no"
        for bad in ("{", "", json.dumps(broken), json.dumps(not_bool), json.dumps(record()) + "\n" + json.dumps(record())):
            code, out, _ = run_cli("rag_triage", ["-"], stdin=bad)
            self.assertEqual(code, 2, bad)
            self.assertIn("error", json.loads(out))
        code, out, _ = run_cli("rag_triage", ["-"], stdin=json.dumps(record()))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["summary"]["stages"]["ok"]["count"], 1)


# --------------------------------------------------------------------------- pack-level checks

FENCE_BLOCK = re.compile(r"```sh\n(.*?)```", re.S)
BANNED_IMPORT = re.compile(
    r"^\s*(?:import|from)\s+(subprocess|socket|ssl|urllib\.request|http\.client|ftplib|smtplib|telnetlib|"
    r"asyncio|multiprocessing|ctypes|shutil|tempfile|webbrowser)\b",
    re.M,
)
BANNED_CALL = re.compile(r"\bos\.(system|popen|remove)\b|(?<![\w.])(eval|exec)\(")
PRIVATE = re.compile(r"/Users/[^/\s]+/|/home/[^/\s]+/|[\w.+-]+@[\w-]+\.[\w.-]+")


def sample_commands():
    for skill in RAG_SKILLS:
        text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
        for block in FENCE_BLOCK.findall(text):
            for line in block.splitlines():
                if line.startswith("python3 scripts/"):
                    yield skill, line


# --------------------------------------------------------------------------- hardened input

DEEP = "[" * 100000 + "]" * 100000
ASSETS = {name: path.parents[1] / "assets" for name, path in SCRIPTS.items()}


def single_file_commands(path):
    """One command per entry point that reads `path` as its only varying input."""
    hybrid_assets = ASSETS["hybrid_search"]
    eval_assets = ASSETS["retrieval_metrics"]
    cite_assets = ASSETS["citation_check"]
    return {
        "chunk_audit": ("chunk_audit", [path]),
        "rag_triage": ("rag_triage", [path]),
        "citation answer": ("citation_check", ["--answer", path, "--context", str(cite_assets / "context.json")]),
        "citation context": ("citation_check", ["--answer", str(cite_assets / "answer.json"), "--context", path]),
        "bm25 corpus": ("hybrid_search", ["bm25", "--corpus", path, "--queries", str(hybrid_assets / "queries.jsonl")]),
        "bm25 queries": ("hybrid_search", ["bm25", "--corpus", str(hybrid_assets / "corpus.jsonl"), "--queries", path]),
        "fuse run": ("hybrid_search", ["fuse", str(hybrid_assets / "bm25_run.json"), path]),
        "metrics qrels": ("retrieval_metrics", ["--qrels", path, "--run", str(eval_assets / "bm25_run.json")]),
        "metrics run": ("retrieval_metrics", ["--qrels", str(eval_assets / "qrels.json"), "--run", path]),
        "metrics compare": ("retrieval_metrics", ["--qrels", str(eval_assets / "qrels.json"),
                                                  "--run", str(eval_assets / "bm25_run.json"), "--compare", path]),
    }


class HardenedInputTests(unittest.TestCase):
    def assert_usage_error(self, label, code, out, err):
        self.assertEqual(code, 2, f"{label}: exit {code}\n{err[-400:]}")
        self.assertNotIn("Traceback", err, label)
        self.assertIn("error", json.loads(out), label)

    def test_non_utf8_input_is_unusable_not_a_crash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "latin.txt"
            path.write_bytes(b'{"id": "c1", "text": "caf\xe9"}\n')
            for label, (name, args) in single_file_commands(str(path)).items():
                self.assert_usage_error(label, *run_cli(name, args))

    def test_deeply_nested_json_is_unusable_not_a_crash(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "deep.json"
            path.write_text(DEEP, encoding="utf-8")
            for label, (name, args) in single_file_commands(str(path)).items():
                self.assert_usage_error(label, *run_cli(name, args))

    def test_utf8_bom_is_accepted(self):
        samples = {
            "chunk_audit": ("chunk_audit", ASSETS["chunk_audit"] / "chunks.jsonl", lambda p: [p], 1),
            "rag_triage": ("rag_triage", ASSETS["rag_triage"] / "queries.jsonl", lambda p: [p], None),
            "citation answer": ("citation_check", ASSETS["citation_check"] / "answer.json",
                                lambda p: ["--answer", p, "--context", str(ASSETS["citation_check"] / "context.json")], 0),
            "citation context": ("citation_check", ASSETS["citation_check"] / "context.json",
                                 lambda p: ["--answer", str(ASSETS["citation_check"] / "answer.json"), "--context", p], 0),
            "bm25 corpus": ("hybrid_search", ASSETS["hybrid_search"] / "corpus.jsonl",
                            lambda p: ["bm25", "--corpus", p, "--queries", str(ASSETS["hybrid_search"] / "queries.jsonl")], 0),
            "fuse run": ("hybrid_search", ASSETS["hybrid_search"] / "dense_run.json",
                         lambda p: ["fuse", str(ASSETS["hybrid_search"] / "bm25_run.json"), p], 0),
            "metrics qrels": ("retrieval_metrics", ASSETS["retrieval_metrics"] / "qrels.json",
                              lambda p: ["--qrels", p, "--run", str(ASSETS["retrieval_metrics"] / "bm25_run.json")], 0),
            "metrics run": ("retrieval_metrics", ASSETS["retrieval_metrics"] / "bm25_run.json",
                            lambda p: ["--qrels", str(ASSETS["retrieval_metrics"] / "qrels.json"), "--run", p], 0),
        }
        with tempfile.TemporaryDirectory() as folder:
            for label, (name, source, build, expected) in samples.items():
                plain_code, plain_out, _ = run_cli(name, build(str(source)))
                if expected is not None:
                    self.assertEqual(plain_code, expected, label)
                path = Path(folder) / source.name
                path.write_bytes(b"\xef\xbb\xbf" + source.read_bytes())
                code, out, err = run_cli(name, build(str(path)))
                self.assertEqual((code, out), (plain_code, plain_out), f"{label}\n{err[-300:]}")

    def test_bom_on_stdin_is_accepted(self):
        raw = "﻿" + (ASSETS["rag_triage"] / "queries.jsonl").read_text(encoding="utf-8")
        code, out, _ = run_cli("rag_triage", ["-"], stdin=raw)
        expected = run_cli("rag_triage", [str(ASSETS["rag_triage"] / "queries.jsonl")])
        self.assertEqual((code, out), expected[:2])

    def test_jsonl_lines_may_contain_raw_line_separators(self):
        text = "Reset the router. Then wait." + " " + SENTENCE
        line = json.dumps({"id": "c1", "text": text, "doc_id": "d", "position": 0, "heading": "h"}, ensure_ascii=False)
        self.assertIn(" ", line)
        self.assertEqual(chunk_audit.load_chunks(line + "\r\n")[0]["text"], text)
        record = {"qid": "q x", "gold_ids": ["a"], "gold_in_index": True, "retrieved_ids": ["a"],
                  "context_ids": ["a"], "answer_correct": True, "abstained": False}
        self.assertEqual(len(triage.load_records(json.dumps(record, ensure_ascii=False) + "\n")), 1)
        with tempfile.TemporaryDirectory() as folder:
            corpus = Path(folder) / "corpus.jsonl"
            corpus.write_text(json.dumps({"id": "d1", "text": "reset router"}, ensure_ascii=False) + "\n", encoding="utf-8")
            self.assertEqual(hybrid.load_jsonl(str(corpus), "id")[0]["id"], "d1")

    def test_compare_metric_with_a_non_ascii_digit_is_a_usage_error(self):
        assets = ASSETS["retrieval_metrics"]
        code, out, err = run_cli("retrieval_metrics", [
            "--qrels", str(assets / "qrels.json"), "--run", str(assets / "bm25_run.json"),
            "--compare", str(assets / "fused_run.json"), "--metric", "ndcg@²"])
        self.assert_usage_error("metric", code, out, err)

    def test_non_finite_options_are_usage_errors(self):
        assets = ASSETS["hybrid_search"]
        runs = [str(assets / "bm25_run.json"), str(assets / "dense_run.json")]
        bm25 = ["bm25", "--corpus", str(assets / "corpus.jsonl"), "--queries", str(assets / "queries.jsonl")]
        cases = {
            "fuse k nan": ["fuse", *runs, "--k", "nan"],
            "fuse k inf": ["fuse", *runs, "--k", "inf"],
            "fuse weights inf": ["fuse", *runs, "--weights", "inf,1"],
            "fuse weights nan": ["fuse", *runs, "--weights", "nan,1"],
            "bm25 k1 nan": [*bm25, "--k1", "nan"],
            "bm25 k1 inf": [*bm25, "--k1", "inf"],
            "bm25 b nan": [*bm25, "--b", "nan"],
        }
        for label, args in cases.items():
            self.assert_usage_error(label, *run_cli("hybrid_search", args))
        chunks = str(ASSETS["chunk_audit"] / "chunks.jsonl")
        for option in ("--near-dup-threshold", "--max-overlap-ratio"):
            self.assert_usage_error(option, *run_cli("chunk_audit", [chunks, option, "nan"]))

    def test_output_never_contains_non_finite_numbers(self):
        assets = ASSETS["hybrid_search"]
        code, out, _ = run_cli("hybrid_search", ["fuse", str(assets / "bm25_run.json"), str(assets / "dense_run.json"), "--k", "nan"])
        for token in ("NaN", "Infinity"):
            self.assertNotIn(token, out)

    def test_table_with_single_dash_delimiter_row_is_complete(self):
        table = "| Region | Limit |\n|:-:|:-:|\n| eu | 10 |\n| us | 20 |"
        report = audit([chunk(text=f"{SENTENCE}\n\n{table}\n\n{SENTENCE}")])
        self.assertNotIn("RAG-CHUNK-006", ids(report))
        headerless = audit([chunk(text=f"{SENTENCE}\n\n| eu | 10 |\n| us | 20 |\n\n{SENTENCE}")])
        self.assertIn("RAG-CHUNK-006", ids(headerless))

    def test_cjk_sentence_end_is_a_sentence_end(self):
        words = " ".join(["word"] * 24)
        for mark in "。！？":
            self.assertNotIn("RAG-CHUNK-004", ids(audit([chunk(text=f"{SENTENCE} {words}{mark}")])), mark)
        self.assertIn("RAG-CHUNK-004", ids(audit([chunk(text=f"{SENTENCE} {words} and then the")])))

    def test_quote_of_only_invisible_characters_is_a_missing_quote(self):
        context = {"w1": "The warranty lasts 24 months from the date of purchase."}
        for quote in ("​", "​‍﻿", "­ "):
            claims = [{"text": "The warranty covers accidental damage forever.",
                       "citations": [{"chunk_id": "w1", "quote": quote}]}]
            report = citations.check(False, claims, context)
            self.assertIn("RAG-CITE-002", ids(report), repr(quote))
            self.assertEqual(report["summary"]["quotes_verified"], 0, repr(quote))

    def test_full_width_digits_count_as_the_same_number(self):
        context = {"w1": "The warranty lasts 24 months from the date of purchase."}
        claims = [{"text": "The warranty lasts ２４ months.",
                   "citations": [{"chunk_id": "w1", "quote": "warranty lasts 24 months"}]}]
        self.assertNotIn("RAG-CITE-004", ids(citations.check(False, claims, context)))
        claims[0]["text"] = "The warranty lasts ３６ months."
        self.assertIn("RAG-CITE-004", ids(citations.check(False, claims, context)))

    def test_compare_lists_queries_missing_from_either_run(self):
        qrels = {"q1": {"a": 1}, "q2": {"b": 1}, "q3": {"c": 1}}
        run = {"q1": ["a"], "q2": ["b"], "q3": ["c"]}
        other = {"q3": ["c"]}
        result = metrics.compare(qrels, run, other, "ndcg@10", resamples=50)
        self.assertEqual(result["missing_from_other"], ["q1", "q2"])
        self.assertEqual(result["missing_from_run"], [])
        self.assertEqual(metrics.compare(qrels, other, run, "ndcg@10", resamples=50)["missing_from_run"], ["q1", "q2"])
        full = metrics.compare(qrels, run, run, "ndcg@10", resamples=50)
        self.assertEqual((full["missing_from_run"], full["missing_from_other"]), ([], []))
        assets = ASSETS["retrieval_metrics"]
        with tempfile.TemporaryDirectory() as folder:
            payload = json.loads((assets / "fused_run.json").read_text(encoding="utf-8"))
            dropped = sorted(payload["run"])[:2]
            for qid in dropped:
                del payload["run"][qid]
            partial = Path(folder) / "partial.json"
            partial.write_text(json.dumps(payload), encoding="utf-8")
            code, out, _ = run_cli("retrieval_metrics", ["--qrels", str(assets / "qrels.json"),
                                                         "--run", str(assets / "bm25_run.json"), "--compare", str(partial)])
            report = json.loads(out)
            self.assertEqual(code, 0)
            self.assertEqual(report["compare"]["missing_from_other"], dropped)
            self.assertTrue(any("compare run" in note for note in report["notes"]))


class PackTests(unittest.TestCase):
    def test_every_sample_command_in_a_skill_runs(self):
        commands = list(sample_commands())
        self.assertEqual(len(commands), 7)
        self.assertEqual({skill for skill, _ in commands}, set(RAG_SKILLS) - {"rag-design-review"})
        for skill, line in commands:
            parts = line.split()
            wanted = next((code for fragment, code in DOCUMENTED_EXIT.items() if fragment in line), 0)
            result = subprocess.run(
                [sys.executable, *parts[1:]], capture_output=True, text=True, cwd=SKILLS / skill, timeout=120,
            )
            self.assertEqual(result.returncode, wanted, f"{skill}: {line}\n{result.stderr}")
            self.assertIsInstance(json.loads(result.stdout), dict)
            self.assertEqual(result.stdout, json.dumps(json.loads(result.stdout), indent=2, ensure_ascii=False) + "\n")

    def test_help_works_for_every_script(self):
        for name in SCRIPTS:
            code, out, _ = run_cli(name, ["--help"])
            self.assertEqual(code, 0, name)
            self.assertIn("usage", out.lower())
        for sub in ("bm25", "fuse"):
            code, _, _ = run_cli("hybrid_search", [sub, "--help"])
            self.assertEqual(code, 0)

    def test_scripts_use_only_allowed_modules(self):
        for name, path in SCRIPTS.items():
            source = path.read_text(encoding="utf-8")
            self.assertIsNone(BANNED_IMPORT.search(source), name)
            self.assertIsNone(BANNED_CALL.search(source), name)
            self.assertNotIn("open(path, \"w", source, name)
            self.assertTrue(source.lstrip().startswith("#!/usr/bin/env python3\n\"\"\""), name)
            self.assertIn("does not", source.split('"""')[1], name)

    def test_skill_folders_are_self_contained_and_clean(self):
        link = re.compile(r"\]\(([^)]+)\)")
        for skill in RAG_SKILLS:
            folder = SKILLS / skill
            self.assertTrue((folder / "references" / "sources.md").is_file(), skill)
            for path in folder.rglob("*"):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(PRIVATE.search(text), f"{path}: looks like an address or a home path")
                if path.suffix != ".md":
                    continue
                for target in link.findall(text):
                    if target.startswith("https://"):
                        continue
                    resolved = (path.parent / target).resolve()
                    self.assertTrue(resolved.is_file(), f"{path}: broken link {target}")
                    self.assertIn(folder.resolve(), resolved.parents, f"{path}: link leaves the skill folder")

    def test_sources_lines_follow_the_contract(self):
        line = re.compile(r"^- \[[^\]]+\]\(https://[^)]+\) — .+ Checked \d{4}-\d{2}-\d{2}\.$")
        for skill in RAG_SKILLS:
            entries = [
                row for row in (SKILLS / skill / "references" / "sources.md").read_text(encoding="utf-8").splitlines()
                if row.startswith("- ")
            ]
            self.assertGreaterEqual(len(entries), 3, skill)
            for row in entries:
                self.assertRegex(row, line, skill)

    def test_word_budgets(self):
        for skill in RAG_SKILLS:
            text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
            _, frontmatter, body = text.split("---\n", 2)
            fields = dict(row.split(": ", 1) for row in frontmatter.strip().splitlines())
            self.assertEqual(list(fields), ["name", "description"], skill)
            self.assertEqual(fields["name"], skill)
            description = fields["description"]
            self.assertLessEqual(len(description.split()), 45, skill)
            self.assertLessEqual(len(description), 320, skill)
            self.assertNotIn(": ", description, skill)
            self.assertNotIn(" #", description, skill)
            self.assertIn(". Use when ", description, skill)
            self.assertIn("; not for ", description, skill)
            self.assertLessEqual(len(body.split()), 600, skill)
            for reference in (SKILLS / skill / "references").glob("*.md"):
                self.assertLessEqual(len(reference.read_text(encoding="utf-8").split()), 900, reference)

    def test_routing_hints(self):
        catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
        hints = {skill: catalog["hints"][skill] for skill in RAG_SKILLS}
        self.assertEqual(set(catalog["packs"]["rag"]["skills"]), set(RAG_SKILLS))
        for skill, entries in hints.items():
            self.assertTrue(8 <= len(entries) <= 12, skill)
            self.assertEqual(len(entries), len(set(entries)), skill)
            for entry in entries:
                self.assertFalse(entry.rstrip().endswith("?"), entry)
                self.assertLessEqual(len(entry.split()), 8, entry)


if __name__ == "__main__":
    unittest.main()


class NumberFoldingTests(unittest.TestCase):
    def test_superscripts_subscripts_and_fractions_are_not_numbers(self):
        module = load("citation_check")
        self.assertEqual(module.numbers("area of 120 m\u00b2, CO\u2082 fell, \u00bd cup"), {"120"})

    def test_full_width_digits_still_fold(self):
        module = load("citation_check")
        self.assertEqual(module.numbers("lasts \uff12\uff14 months"), {"24"})

