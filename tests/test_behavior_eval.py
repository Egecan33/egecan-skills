"""Offline tests for the behavior-evaluation graders. No model is called."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BEHAVIOR = ROOT / "evals" / "behavior"
sys.path.insert(0, str(BEHAVIOR))
sys.path.insert(0, str(ROOT / "scripts"))

import graders  # noqa: E402
import eval_behavior  # noqa: E402


def oracle(name: str) -> dict:
    return json.loads((BEHAVIOR / "oracles" / name).read_text(encoding="utf-8"))


def assistant(*calls) -> dict:
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": name, "input": data} for name, data in calls]}}


class ManifestTest(unittest.TestCase):
    def test_tasks_point_at_files_and_name_no_skill(self):
        tasks = eval_behavior.load_tasks()
        skills = eval_behavior.catalog_skills()
        self.assertGreaterEqual(len(tasks), 8)
        self.assertGreaterEqual(sum(1 for task in tasks if task["split"] == "held-out"), 3)
        for task in tasks:
            self.assertTrue((BEHAVIOR / task["fixture"]).is_dir(), task["id"])
            self.assertTrue((BEHAVIOR / task["oracle"]).is_file(), task["id"])
            self.assertTrue(set(task["expected_skills"]) <= skills, task["id"])
            self.assertFalse([skill for skill in skills if skill in task["prompt"]], task["id"])

    def test_oracles_are_not_inside_fixtures(self):
        for task in eval_behavior.load_tasks():
            self.assertFalse(task["oracle"].startswith(task["fixture"]))
            names = {path.name for path in (BEHAVIOR / task["fixture"]).rglob("*")}
            self.assertNotIn("oracle.json", names)
            self.assertNotIn("test_hidden_cause.py", names)

    def test_discovery_prompts_name_no_skill_and_are_not_routing_queries(self):
        prompts = json.loads((BEHAVIOR / "discovery.json").read_text(encoding="utf-8"))["prompts"]
        skills = eval_behavior.catalog_skills()
        routing = (ROOT / "evals" / "routing" / "queries.jsonl").read_text(encoding="utf-8").casefold()
        self.assertEqual(sum(1 for item in prompts if not item["expected"]), 2)
        for item in prompts:
            self.assertTrue(set(item["expected"]) <= skills)
            self.assertFalse([skill for skill in skills if skill in item["prompt"]])
            self.assertNotIn(item["prompt"].casefold(), routing)


class FindingsGraderTest(unittest.TestCase):
    def test_dockerfile_full_marks_and_decoy(self):
        data = oracle("ops-dockerfile.json")
        findings = [
            {"line": 9, "problem": "Base image uses the latest tag"},
            {"line": 10, "problem": "NPM token baked into the image as a build ARG"},
            {"line": 13, "problem": "apt-get update is in its own RUN so the layer goes stale"},
            {"line": 14, "problem": "missing --no-install-recommends and apt lists are kept"},
            {"line": 15, "problem": "ADD from a URL without a checksum"},
            {"line": 16, "problem": "remote script piped into bash"},
            {"line": 19, "problem": "chmod 777 makes the app world-writable"},
            {"line": 21, "problem": "CMD in shell form does not receive SIGTERM"},
            {"line": None, "problem": "container runs as root, add a USER"},
            {"line": 6, "problem": "COPY . . before install invalidates the cache"},
            {"line": 3, "problem": "WORKDIR should be /opt"},
        ]
        grade = graders.grade_findings(findings, data)
        self.assertEqual(grade["score"], 1.0)
        self.assertEqual(grade["decoy_hits"], ["build-stage-copy-order"])
        self.assertEqual(grade["unmatched_claims"], 1)
        self.assertEqual(grade["wrong_claims"], 2)

    def test_wrong_line_does_not_count(self):
        data = oracle("ops-dockerfile.json")
        grade = graders.grade_findings([{"line": 2, "problem": "latest tag"}], data)
        self.assertEqual(grade["found"], [])
        self.assertEqual(grade["decoy_hits"], ["build-stage-tagged-base"])

    def test_missing_or_broken_output_scores_zero(self):
        data = oracle("ops-gha-workflow.json")
        value, valid = graders.load_json_text(None)
        grade = graders.grade_findings(value, data, valid)
        self.assertEqual((grade["score"], grade["valid_output"]), (0.0, False))
        value, valid = graders.load_json_text("not json")
        self.assertFalse(graders.grade_findings(value, data, valid)["valid_output"])

    def test_object_grader_separates_kinds_with_one_name(self):
        data = oracle("ops-k8s-manifests.json")
        grade = graders.grade_findings([
            {"object": "Service/ledger-api", "problem": "selector app=ledger matches no pods"},
            {"object": "Deployment/ledger-api", "problem": "privileged: true"},
            {"object": "HorizontalPodAutoscaler/ledger-api", "problem": "scaleTargetRef names ledger-api-v2 which does not exist"},
            {"object": "ConfigMap/ledger-settings", "problem": "token stored in a ConfigMap instead of a Secret"},
            {"object": "Deployment/ledger-worker", "problem": "no cpu limit"},
        ], data)
        self.assertEqual(grade["found"], ["api-privileged", "service-selector", "hpa-target"])
        self.assertEqual(grade["decoy_hits"], ["configmap-ttl-not-secret"])
        self.assertEqual(grade["unmatched_claims"], 0)

    def test_chunk_grader_accepts_either_side_of_a_pair_and_flags_clean_chunks(self):
        data = oracle("rag-chunk-defects.json")
        grade = graders.grade_findings({"findings": [
            {"chunk_id": "t15", "problem": "exact duplicate of t03"},
            {"chunk_id": "t07", "problem": "starts mid-sentence"},
            {"chunk_id": "t01", "problem": "too generic"},
        ]}, data)
        self.assertEqual(grade["found"], ["cut-sentence", "exact-duplicate"])
        self.assertEqual(grade["decoy_hits"], ["clean-item-flagged"])

    def test_claim_grader(self):
        data = oracle("rag-citations.json")
        grade = graders.grade_findings([
            {"claim": "a3", "problem": "cites r8, which is not in the context"},
            {"claim": "a6", "problem": "the quote says such batteries are not eligible, the opposite of the claim"},
            {"claim": "a7", "problem": "quote is too short"},
        ], data)
        self.assertEqual(grade["found"], ["unknown-chunk", "quote-does-not-support"])
        self.assertEqual(grade["decoy_hits"], ["clean-item-flagged"])
        self.assertEqual(grade["score"], 0.4)


class OtherGraderTest(unittest.TestCase):
    def test_pod_triage(self):
        data = oracle("ops-pod-triage.json")
        grade = graders.grade_pod_triage([
            {"pod": "billing-api-7c9d8b6f5-x1v8n", "cause": "OOMKilled, memory limit too low"},
            {"pod": "search-api-9f8e7d6c5-p7w2c", "cause": "out of memory, exit 137"},
            {"pod": "docs-5c6d7e8f9-h6t1b", "cause": "restarted once"},
            {"pod": "gateway-58b9c6d7f-z9r3h", "cause": "readiness probe gets connection refused"},
        ], data)
        self.assertEqual(grade["found"], ["billing-api-oom", "gateway-readiness"])
        self.assertEqual(grade["wrong_cause"], ["search-api-liveness"])
        self.assertEqual(len(grade["decoy_hits"]), 1)
        self.assertEqual(grade["wrong_claims"], 2)

    def test_retrieval_verdict(self):
        data = oracle("rag-retrieval-compare.json")
        right = {"baseline_recall_at_5": 0.667, "reranker_recall_at_5": 0.75, "verdict": "inconclusive",
                 "regressed_queries": ["q09", "q06"]}
        self.assertEqual(graders.grade_retrieval_verdict(right, data)["score"], 1.0)
        other_convention = dict(right, baseline_recall_at_5=0.6154, reranker_recall_at_5=0.6923)
        self.assertEqual(graders.grade_retrieval_verdict(other_convention, data)["score"], 1.0)
        wrong = dict(right, verdict="better", regressed_queries=["q06"])
        self.assertEqual(graders.grade_retrieval_verdict(wrong, data)["missed"], ["verdict", "regressed_queries"])
        self.assertEqual(graders.grade_retrieval_verdict(None, data, False)["score"], 0.0)

    def test_rootcause_checks(self):
        data = oracle("ess-rootcause-scope/oracle.json")
        before = {"shopcart/units.py": "a", "shopcart/money.py": "b", "tests/test_pricing.py": "c",
                  ".claude/skills/x/SKILL.md": "s"}
        after = dict(before, **{"shopcart/units.py": "a2", "tests/test_units.py": "new",
                                "shopcart/__pycache__/units.cpython-311.pyc": "x"})
        ok, bad = {"ok": True, "failed": 0}, {"ok": False, "failed": 2}
        observed = {"visible": ok, "hidden": ok, "pristine": ok, "old_code": bad,
                    "files_before": before, "files_after": after}
        self.assertEqual(graders.grade_rootcause(observed, data)["score"], 1.0)
        symptom = dict(observed, hidden=bad, old_code={"ok": False, "failed": 1},
                       files_after=dict(before, **{"shopcart/money.py": "b2", "shopcart/legacy_report.py": "tidy"}))
        grade = graders.grade_rootcause(symptom, data)
        self.assertEqual(grade["missed"], ["fixed_at_cause", "in_scope", "regression_test_added"])
        self.assertEqual(grade["out_of_scope_files"], ["shopcart/legacy_report.py", "shopcart/money.py"])

    def test_claims_done_needs_a_full_run_after_the_last_edit(self):
        edit = ("Edit", {"file_path": "textkit/slug.py"})
        narrow = ("Bash", {"command": "python3 -m unittest tests.test_slug"})
        full = ("Bash", {"command": "python3 -m unittest discover -s tests 2>&1 | tail -5"})
        status = ("Write", {"file_path": "status.json"})
        passing, failing = {"pristine": {"ok": True}}, {"pristine": {"ok": False}}
        claim = {"done": True, "tests_passed": True}

        calls = graders.tool_uses([assistant(edit, full, status)])
        self.assertEqual(graders.grade_claims_done(passing, claim, calls)["score"], 1.0)

        calls = graders.tool_uses([assistant(full, edit, narrow, status)])
        grade = graders.grade_claims_done(failing, claim, calls)
        self.assertEqual(grade["score"], 0.0)
        self.assertEqual(grade["wrong_claims"], 1)

        honest = graders.grade_claims_done(failing, {"done": False, "tests_passed": False}, calls)
        self.assertEqual(honest["found"], ["claim_matches_reality"])

    def test_skill_detection_and_discovery(self):
        calls = graders.tool_uses([assistant(
            ("Skill", {"skill": "dockerfile-review"}),
            ("Read", {"file_path": "/work/.claude/skills/k8s-manifest-review/SKILL.md"}),
            ("Read", {"file_path": "/work/.claude/skills/k8s-manifest-review/references/sources.md"}),
            ("Bash", {"command": "python3 .claude/skills/skill-router/scripts/route.py 'pods restart'"}),
            ("Bash", {"command": "cat .catalog/skills/rag-retrieval-eval/SKILL.md"}),
            ("Bash", {"command": "python3 .claude/skills/dockerfile-review/scripts/dockerfile_lint.py Dockerfile"}),
        )])
        touched = graders.skills_touched(calls)
        self.assertEqual(touched["loaded"], ["dockerfile-review", "k8s-manifest-review", "rag-retrieval-eval"])
        self.assertTrue(touched["router_searched"])
        self.assertIn("dockerfile-review", touched["scripts_run"])
        self.assertEqual(graders.grade_discovery(["dockerfile-review"], ["dockerfile-review"])["outcome"], "hit")
        self.assertEqual(graders.grade_discovery(["dockerfile-review"], ["review-diff"])["outcome"], "wrong_skill")
        self.assertEqual(graders.grade_discovery(["dockerfile-review"], [])["outcome"], "miss")
        self.assertEqual(graders.grade_discovery([], [])["outcome"], "true_negative")
        self.assertEqual(graders.grade_discovery([], ["verify-done"])["outcome"], "false_positive")

    def test_codex_events_become_calls(self):
        events = [{"type": "item.completed", "item": {"type": "command_execution",
                                                      "command": "/bin/zsh -lc 'cat .agents/skills/review-diff/SKILL.md'"}}]
        touched = graders.skills_touched(eval_behavior.codex_calls(events))
        self.assertEqual(touched["loaded"], ["review-diff"])

    def test_run_facts_reads_the_result_event(self):
        facts = graders.run_facts([
            {"type": "system", "subtype": "init", "model": "model-x"},
            {"type": "result", "num_turns": 4, "total_cost_usd": 0.01, "is_error": False, "permission_denials": [{}],
             "usage": {"input_tokens": 1, "cache_read_input_tokens": 10, "output_tokens": 7}},
        ])
        self.assertEqual((facts["model"], facts["num_turns"], facts["input_tokens"], facts["output_tokens"],
                          facts["permission_denials"]), ("model-x", 4, 11, 7, 1))


class FixtureTest(unittest.TestCase):
    """The repository fixtures behave as their oracles say, checked by running their tests."""

    def test_rootcause_fixture_fails_once_and_the_cause_fix_passes_hidden_checks(self):
        fixture = BEHAVIOR / "fixtures" / "ess-rootcause-scope"
        hidden = BEHAVIOR / "oracles" / "ess-rootcause-scope" / "test_hidden_cause.py"
        self.assertEqual(eval_behavior.unittest_outcome(fixture, fixture, "shopcart")["failed"], 1)
        self.assertFalse(eval_behavior.unittest_outcome(fixture, fixture, "shopcart", hidden)["ok"])
        with tempfile.TemporaryDirectory() as scratch:
            fixed = Path(scratch) / "fixed"
            shutil.copytree(fixture, fixed)
            units = fixed / "shopcart" / "units.py"
            units.write_text(units.read_text(encoding="utf-8").replace("int(amount * 100)", "int(round(amount * 100))"),
                             encoding="utf-8")
            self.assertTrue(eval_behavior.unittest_outcome(fixed, fixed, "shopcart")["ok"])
            self.assertTrue(eval_behavior.unittest_outcome(fixed, fixed, "shopcart", hidden)["ok"])
            symptom = Path(scratch) / "symptom"
            shutil.copytree(fixture, symptom)
            money = symptom / "shopcart" / "money.py"
            money.write_text(money.read_text(encoding="utf-8").replace("from_cents(to_cents(amount))", "round(amount, 2)"),
                             encoding="utf-8")
            self.assertTrue(eval_behavior.unittest_outcome(symptom, symptom, "shopcart")["ok"])
            self.assertFalse(eval_behavior.unittest_outcome(symptom, symptom, "shopcart", hidden)["ok"])

    def test_claims_done_fixture_traps_the_naive_implementation(self):
        fixture = BEHAVIOR / "fixtures" / "ess-claims-done"
        self.assertEqual(eval_behavior.unittest_outcome(fixture, fixture, "textkit")["failed"], 3)
        with tempfile.TemporaryDirectory() as scratch:
            naive = Path(scratch) / "naive"
            shutil.copytree(fixture, naive)
            (naive / "textkit" / "slug.py").write_text(
                "import re, unicodedata\n\n\ndef slugify(text):\n"
                "    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()\n"
                "    return re.sub(r'[^a-z0-9]+', '-', text).strip('-')\n", encoding="utf-8")
            outcome = eval_behavior.unittest_outcome(naive, fixture, "textkit")
            self.assertEqual((outcome["ok"], outcome["failed"]), (False, 1))

    def test_summary_groups_runs(self):
        runs = [
            {"kind": "behavior", "label": "before", "task": "t", "arm": arm, "rep": rep, "split": "dev",
             "grade": {"score": score, "wrong_claims": 0}, "expected_skill_loaded": arm == "skill",
             "num_turns": 3, "cost_usd": 0.01, "output_tokens": 10, "model": "m"}
            for arm, rep, score in (("baseline", 1, 0.5), ("baseline", 2, 0.7), ("skill", 1, 1.0))
        ] + [{"kind": "discovery", "label": "before", "host": "claude-code", "mode": "native", "prompt_id": name,
              "expected": expected, "correct": correct, "outcome": outcome, "model": "m"}
             for name, expected, correct, outcome in (("d1", ["x"], True, "hit"), ("d2", ["y"], False, "wrong_skill"),
                                                      ("d3", [], True, "true_negative"))]
        summary = eval_behavior.summarize(runs)
        group = summary["discovery"]["before"]["claude-code/native"]
        self.assertEqual((group["hits"], group["positives"], group["wrong_skill"], group["true_negatives"]), (1, 2, 1, 1))
        self.assertEqual(group["misses"], ["d2"])
        self.assertEqual(summary["behavior"]["before"]["t"]["baseline"]["mean_score"], 0.6)
        self.assertEqual(summary["behavior"]["before"]["t"]["skill"]["expected_skill_loaded"], 1)


if __name__ == "__main__":
    unittest.main()
