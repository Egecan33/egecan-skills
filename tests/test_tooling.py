"""Tests for the catalog contract, the router, the budget table, the routing eval and the installer."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


validator = module("validate_package", "scripts/validate_package.py")
budget = module("context_budget", "scripts/context_budget.py")
routing = module("eval_routing", "scripts/eval_routing.py")
route = module("route", "skills/skill-router/scripts/route.py")


def run(*args, **kwargs):
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, **kwargs)


class ContractTests(unittest.TestCase):
    """Each rule in docs/AUTHORING.md has a mutation that the validator must reject."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "package"
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns("__pycache__", ".git", "eval-runs"))
        self.skill = self.root / "skills/verify-done/SKILL.md"

    def tearDown(self):
        self.temp.cleanup()

    def errors(self):
        return validator.validate(self.root)[0]

    def edit(self, path, old, new):
        path = self.root / path
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def edit_json(self, path, change):
        path = self.root / path
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_repository_passes(self):
        self.assertEqual(self.errors(), [])

    def test_description_over_budget(self):
        self.edit("skills/verify-done/SKILL.md", "not for reviewing", "not for " + "padding " * 40 + "reviewing")
        self.assertTrue(any("description over budget" in e for e in self.errors()))

    def test_body_over_budget(self):
        with self.skill.open("a", encoding="utf-8") as handle:
            handle.write("\n" + "word " * 700)
        self.assertTrue(any("body over budget" in e for e in self.errors()))

    def test_reference_over_budget(self):
        with (self.root / "skills/verify-done/references/ledger.md").open("a", encoding="utf-8") as handle:
            handle.write("\n" + "word " * 1000)
        self.assertTrue(any("reference over budget" in e for e in self.errors()))

    def test_skill_missing_from_catalog(self):
        self.edit_json("catalog.json", lambda d: d["packs"]["essentials"]["skills"].remove("verify-done"))
        self.assertTrue(any("skill set mismatch" in e for e in self.errors()))

    def test_skill_in_two_packs(self):
        self.edit_json("catalog.json", lambda d: d["packs"]["rag"]["skills"].append("verify-done"))
        self.assertTrue(any("listed in both" in e for e in self.errors()))

    def test_skill_needs_hints(self):
        self.edit_json("catalog.json", lambda d: d["hints"].pop("verify-done"))
        self.assertTrue(any("needs at least six search hints" in e for e in self.errors()))

    def test_sourced_pack_needs_sources(self):
        (self.root / "skills/rag-retrieval-eval/references/sources.md").unlink()
        report = self.errors()
        self.assertTrue(any("requires references/sources.md" in e for e in report), report)

    def test_plugin_manifest_must_match_catalog(self):
        self.edit_json(".claude-plugin/marketplace.json", lambda d: d["plugins"][0]["skills"].pop())
        self.assertTrue(any("marketplace.json" in e for e in self.errors()))

    def test_working_agreement_must_not_drift(self):
        self.edit("AGENTS.md", "Scale the ceremony to the risk.", "Always write a plan.")
        self.assertTrue(any("essentials core unchanged" in e for e in self.errors()))

    def test_working_agreement_over_budget(self):
        self.edit("essentials/AGENTS.md", "<!-- essentials:end -->", "extra " * 300 + "<!-- essentials:end -->")
        self.assertTrue(any("core over budget" in e for e in self.errors()))

    def test_routing_query_pasted_into_hints_is_rejected(self):
        first = json.loads((self.root / "evals/routing/queries.jsonl").read_text(encoding="utf-8").splitlines()[0])
        self.edit_json("catalog.json", lambda d: d["hints"]["verify-done"].append(first["query"]))
        self.assertTrue(any("appears in indexed skill text or hints" in e for e in self.errors()))

    def test_routing_label_must_be_a_skill(self):
        path = self.root / "evals/routing/queries.jsonl"
        row = {"id": "bad-label", "query": "three words here", "expect": "no-such-skill", "lang": "en"}
        path.write_text(path.read_text(encoding="utf-8") + json.dumps(row) + "\n", encoding="utf-8")
        self.assertTrue(any("expect must be a routable skill" in e for e in self.errors()))


class ScriptSafetyTests(unittest.TestCase):
    """Bundled scripts may read and compute, nothing else."""

    def check(self, source):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tool.py"
            path.write_text('"""Docstring."""\n' + source, encoding="utf-8")
            return validator.check_script(path)

    def test_plain_reader_passes(self):
        self.assertEqual(self.check("import json\nfrom pathlib import Path\nPath('x').read_text()\nopen('x')\n"), [])

    def test_third_party_import(self):
        self.assertTrue(any("third-party import: yaml" in e for e in self.check("import yaml\n")))

    def test_subprocess_and_network(self):
        for source in ("import subprocess\n", "from urllib import request\n", "import urllib.request\n", "import socket\n"):
            self.assertTrue(any("import not allowed" in e for e in self.check(source)), source)

    def test_writes_and_deletes(self):
        for source in ("open('x', 'w')\n", "from pathlib import Path\nPath('x').write_text('y')\n",
                       "from pathlib import Path\nPath('x').open('a')\n", "import os\nos.remove('x')\n",
                       "from pathlib import Path\nPath('x').unlink()\n", "mode = 'w'\nopen('x', mode)\n"):
            self.assertTrue(self.check(source), source)

    def test_list_remove_is_not_a_file_delete(self):
        self.assertEqual(self.check("items = [1]\nitems.remove(1)\n"), [])

    def test_dynamic_code(self):
        for source in ("eval('1')\n", "exec('x = 1')\n", "import os\nos.system('ls')\n"):
            self.assertTrue(any("call not allowed" in e for e in self.check(source)), source)

    def test_missing_docstring(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "tool.py"
            path.write_text("import json\n", encoding="utf-8")
            self.assertTrue(any("docstring" in e for e in validator.check_script(path)))

    def test_every_bundled_script_is_clean(self):
        scripts = sorted(ROOT.glob("skills/*/scripts/*.py"))
        self.assertGreaterEqual(len(scripts), 10)
        for path in scripts:
            self.assertEqual(validator.check_script(path), [], path)


class RouterTests(unittest.TestCase):
    def setUp(self):
        self.router = route.Router(route.load(ROOT / "skills"))

    def top(self, query):
        return [c["skill"] for c in self.router.search(query, top=3)["candidates"]]

    def test_turkish_letters_fold_to_ascii(self):
        self.assertEqual(route.tokens("çalışmıyor"), route.tokens("calismiyor"))

    def test_camel_case_is_indexed_whole_and_in_parts(self):
        found = route.tokens("CrashLoopBackOff")
        self.assertIn("crashloopbackoff", found)
        self.assertIn("crash", found)
        self.assertIn("loop", found)

    def test_stopwords_and_plurals(self):
        self.assertEqual(route.tokens("the pods are failing"), ["pod", "fail"])

    def test_bm25_prefers_the_document_with_the_rare_term(self):
        index = route.BM25([["alpha", "beta"], ["alpha", "gamma"], ["alpha", "alpha"]])
        scores = index.scores(["gamma"])
        self.assertEqual(scores.index(max(scores)), 1)
        self.assertEqual(scores[0], 0.0)

    def test_bm25_idf_is_never_negative(self):
        index = route.BM25([["common"], ["common"], ["common", "rare"]])
        self.assertGreaterEqual(min(index.idf.values()), 0.0)

    def test_character_ranker_tolerates_a_typo(self):
        index = route.CharIndex([["kubernetes"], ["postgres"]])
        scores = index.scores(["kubernets"])
        self.assertGreater(scores[0], scores[1])

    def test_router_never_returns_itself(self):
        self.assertNotIn("skill-router", [s["skill"] for s in self.router.skills])

    def test_obvious_queries_route_correctly(self):
        self.assertEqual(self.top("row level security policy lets one tenant read another tenant's rows")[0],
                         "postgres-tenant-isolation")
        self.assertEqual(self.top("pod stuck in CrashLoopBackOff, exit code 137")[0], "k8s-workload-triage")
        self.assertEqual(self.top("measure recall@10 and nDCG for our retriever on a labeled query set")[0],
                         "rag-retrieval-eval")

    def test_unknown_vocabulary_is_not_confident(self):
        result = self.router.search("zxqv wvut plomb")
        self.assertFalse(result["confident"])

    def test_candidates_carry_what_the_agent_needs(self):
        candidate = self.router.search("review this pull request diff")["candidates"][0]
        self.assertTrue(Path(candidate["path"]).is_file())
        self.assertTrue(candidate["description"])
        self.assertIn("ranks", candidate)

    def test_cli_finds_the_catalog_through_a_link(self):
        with tempfile.TemporaryDirectory() as temp:
            link = Path(temp) / "skill-router"
            link.symlink_to(ROOT / "skills/skill-router", target_is_directory=True)
            env = {k: v for k, v in os.environ.items() if k != "EGECAN_SKILLS_DIR"}
            result = run(link / "scripts/route.py", "dockerfile runs as root", env=env)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(json.loads(result.stdout)["candidates"][0]["skill"], "dockerfile-review")

    def bad_catalog(self, temp, manifest=None, skill_bytes=None):
        skills = Path(temp) / "cat" / "skills"
        for name in ("alpha-skill", "beta-skill"):
            (skills / name).mkdir(parents=True)
            (skills / name / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Lint a docker file. Use when asked.\n---\n\n# {name}\n", encoding="utf-8")
        if manifest is not None:
            (skills.parent / "catalog.json").write_text(manifest, encoding="utf-8")
        if skill_bytes is not None:
            (skills / "beta-skill" / "SKILL.md").write_bytes(skill_bytes)
        return skills

    def test_cli_bad_catalog_is_unusable_input_not_a_traceback(self):
        env = {k: v for k, v in os.environ.items() if k != "EGECAN_SKILLS_DIR"}
        script = ROOT / "skills/skill-router/scripts/route.py"
        cases = [("[]", None), ("{not json", None), ('{"hints": [], "packs": {}}', None),
                 ('{"hints": {"alpha-skill": "docker"}, "packs": {"p": []}}', None),
                 ("[" * 100000 + "]" * 100000, None), (None, b"\xff\xfe\x00bad")]
        for manifest, skill_bytes in cases:
            with self.subTest(manifest=(manifest or "bad SKILL.md")[:20]), tempfile.TemporaryDirectory() as temp:
                skills = self.bad_catalog(temp, manifest, skill_bytes)
                result = run(script, "docker lint", "--catalog", skills, env=env)
                self.assertEqual(result.returncode, 2, result.stderr[-300:])
                self.assertIn("error", json.loads(result.stdout))

    def test_cli_minimal_catalog_without_manifest_works(self):
        env = {k: v for k, v in os.environ.items() if k != "EGECAN_SKILLS_DIR"}
        with tempfile.TemporaryDirectory() as temp:
            skills = self.bad_catalog(temp)
            result = run(ROOT / "skills/skill-router/scripts/route.py", "docker lint", "--catalog", skills, env=env)
        self.assertEqual(result.returncode, 0, result.stderr[-300:])
        self.assertEqual(json.loads(result.stdout)["candidates"][0]["pack"], None)

    def test_cli_explicit_catalog_that_does_not_exist_is_not_replaced(self):
        env = {k: v for k, v in os.environ.items() if k != "EGECAN_SKILLS_DIR"}
        script = ROOT / "skills/skill-router/scripts/route.py"
        with tempfile.TemporaryDirectory() as temp:
            for missing in (Path(temp) / "nowhere" / "skills", Path(temp), ""):
                result = run(script, "dockerfile runs as root", "--catalog", missing, env=env)
                self.assertEqual(result.returncode, 2, result.stdout[:200])
                self.assertIn("error", json.loads(result.stdout))

    def test_cli_copied_alone_reports_missing_catalog(self):
        with tempfile.TemporaryDirectory() as temp:
            shutil.copytree(ROOT / "skills/skill-router", Path(temp) / "only/skill-router")
            env = {k: v for k, v in os.environ.items() if k != "EGECAN_SKILLS_DIR"}
            script = Path(temp) / "only/skill-router/scripts/route.py"
            alone = run(script, "anything at all", env=env)
            pointed = run(script, "dockerfile runs as root", "--catalog", ROOT / "skills", env=env)
        self.assertEqual(alone.returncode, 2)
        self.assertIn("catalog not found", alone.stdout)
        self.assertEqual(pointed.returncode, 0)


class MeasurementTests(unittest.TestCase):
    def test_budget_counts_every_pack(self):
        data = budget.measure()
        catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
        self.assertEqual(set(data["packs"]), set(catalog["packs"]))
        self.assertGreater(data["core"]["tokens"], 0)
        self.assertLess(data["packs"]["router"]["always_tokens"], data["all_native"]["always_tokens"])

    def test_readme_tables_are_current(self):
        for script in ("scripts/context_budget.py", "scripts/eval_routing.py"):
            result = run(ROOT / script, "--check")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_split_is_stable_and_roughly_even(self):
        rows = routing.load_queries()
        self.assertEqual([r["split"] for r in rows], [routing.split_of(r["id"]) for r in rows])
        share = sum(r["split"] == "test" for r in rows) / len(rows)
        self.assertTrue(0.4 < share < 0.6, share)

    def test_blind_and_legacy_queries_are_both_loaded(self):
        sources = {r["source"] for r in routing.load_queries()}
        self.assertEqual(sources, {"blind", "legacy"})

    def test_summary_arithmetic(self):
        rows = [{"kind": "positive", "rank": 1, "ranked": ["a"], "skill": "a", "confident": True},
                {"kind": "positive", "rank": 2, "ranked": ["b", "a"], "skill": "a", "confident": True},
                {"kind": "positive", "rank": None, "ranked": ["b"], "skill": "a", "confident": False},
                {"kind": "out-of-scope", "rank": None, "ranked": ["b"], "skill": None, "confident": False},
                {"kind": "near-miss", "rank": 1, "ranked": ["a"], "skill": "a", "confident": True}]
        summary = routing.summarize(rows)
        self.assertAlmostEqual(summary["top1"], 1 / 3)
        self.assertAlmostEqual(summary["top3"], 2 / 3)
        self.assertAlmostEqual(summary["mrr"], 0.5)
        self.assertEqual(summary["out_of_scope_flagged"], 1.0)
        self.assertEqual(summary["near_miss_not_first"], 0.0)


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dest = Path(self.temp.name) / "skills"
        self.script = ROOT / "scripts/install.py"

    def tearDown(self):
        self.temp.cleanup()

    def test_project_flag_installs_skills_into_the_project(self):
        project = Path(self.temp.name) / "scoped"
        project.mkdir()
        plan = json.loads(run(self.script, "router", "--project", project).stdout)
        self.assertEqual(Path(plan["destination"]), project.resolve() / ".claude/skills")
        codex = json.loads(run(self.script, "router", "--project", project, "--host", "codex").stdout)
        self.assertEqual(Path(codex["destination"]), project.resolve() / ".agents/skills")
        both = run(self.script, "router", "--project", project, "--dest", project / "x")
        self.assertEqual(both.returncode, 2)

    def test_dry_run_changes_nothing(self):
        result = run(self.script, "pack", "ops", "--dest", self.dest)
        self.assertEqual(result.returncode, 0)
        self.assertFalse(json.loads(result.stdout)["applied"])
        self.assertFalse(self.dest.exists())

    def test_router_is_linked_and_never_overwritten(self):
        first = json.loads(run(self.script, "router", "--dest", self.dest, "--apply").stdout)
        self.assertEqual([s["action"] for s in first["steps"]], ["link"])
        self.assertTrue((self.dest / "skill-router").is_symlink())
        self.assertTrue((self.dest / "skill-router/SKILL.md").is_file())
        second = json.loads(run(self.script, "router", "--dest", self.dest, "--apply").stdout)
        self.assertEqual([s["action"] for s in second["steps"]], ["skip: already exists"])

    def test_pack_copy_is_standalone(self):
        run(self.script, "pack", "ops", "--dest", self.dest, "--apply", "--copy")
        catalog = json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))
        for name in catalog["packs"]["ops"]["skills"]:
            self.assertTrue((self.dest / name / "SKILL.md").is_file())
            self.assertFalse((self.dest / name).is_symlink())

    def test_unknown_pack_is_an_error(self):
        self.assertEqual(run(self.script, "pack", "nope", "--dest", self.dest).returncode, 2)

    def test_working_agreement_is_added_once(self):
        project = Path(self.temp.name) / "project"
        project.mkdir()
        (project / "AGENTS.md").write_text("# My project\n", encoding="utf-8")
        first = json.loads(run(self.script, "core", "--project", project, "--apply").stdout)
        second = json.loads(run(self.script, "core", "--project", project, "--apply").stdout)
        text = (project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(first["core"]["action"], "append")
        self.assertTrue(second["core"]["action"].startswith("skip"))
        self.assertTrue(text.startswith("# My project\n"))
        self.assertEqual(text.count("<!-- essentials:start"), 1)


if __name__ == "__main__":
    unittest.main()
