"""Tests for game-studio-crew/scripts/studio_gate.py.

Every check id has a failing control (reported) and a passing control (not
reported), starting from the shipped sample. Gate order, the contrast
formula, CLI exit codes and the SKILL.md sample commands are covered too.
"""

import ast
import copy
import importlib.util
import json
import re
import shlex
import subprocess
import tempfile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "game-studio-crew"
SCRIPT = SKILL / "scripts" / "studio_gate.py"
BANNED = {"subprocess", "socket", "ssl", "urllib.request", "http.client", "asyncio", "multiprocessing", "ctypes",
          "shutil", "tempfile", "webbrowser", "os"}

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("studio_gate", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
SHIPPED = json.loads((SKILL / "assets" / "studio-shipped.json").read_text(encoding="utf-8"))


def changed(edit):
    data = copy.deepcopy(SHIPPED)
    edit(data)
    return data


def review(data, max_rounds=5):
    findings, open_gate, passed = gate.review(data, max_rounds)
    return {f["id"] for f in findings}, (open_gate or {}).get("gate"), (open_gate or {}).get("next_role"), findings


def cli(*args, stdin=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True, timeout=60)


class GateTests(unittest.TestCase):
    def test_shipped_sample_passes_every_gate(self):
        ids, open_gate, role, _ = review(SHIPPED)
        self.assertEqual((ids, open_gate, role), (set(), None, None))

    def test_every_documented_check_has_a_control_below(self):
        documented = set(re.findall(r"GAME-[A-Z]+-\d{3}", gate.__doc__))
        tested = set(re.findall(r"GAME-[A-Z]+-\d{3}", Path(__file__).read_text(encoding="utf-8")))
        self.assertEqual(documented - tested, set())

    def assert_opens(self, edit, check, name, role, text):
        ids, open_gate, next_role, findings = review(changed(edit))
        self.assertEqual((ids, open_gate, next_role), ({check}, name, role))
        self.assertTrue(any(text in f["where"] + " " + f["message"] for f in findings), findings)
        for finding in findings:
            self.assertEqual(set(finding), {"id", "severity", "where", "message", "fix"})

    def test_gate_001_concept(self):
        for edit, text in [
            (lambda d: d["design"].update(pillars=[]), "pillars"),
            (lambda d: d["design"].update(pillars=["a", "b", "c", "d"]), "pillars"),
            (lambda d: d["design"].pop("experience"), "experience"),
            (lambda d: d["design"].update(core_loop=["move", "score"]), "core_loop"),
            (lambda d: d["design"].update(cut_list=[]), "cut_list"),
            (lambda d: d["design"].update(rubric=d["design"]["rubric"][:2]), "rubric"),
            (lambda d: d["design"].update(rubric=[{"id": "R1"}, {"id": "R2"}, {"id": "R3"}]), "rubric"),
            (lambda d: d.pop("design"), "pillars"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-001", "concept", "designer", text)

    def test_gate_002_art(self):
        def dim(d):
            d["art"]["palette"][3]["hex"] = "#24506B"
        def low_text(d):
            d["art"]["palette"][1]["hex"] = "#5C6F80"
        for edit, text in [
            (dim, "below 3.0"),
            (low_text, "below 4.5"),
            (lambda d: d["art"].update(palette=d["art"]["palette"][:2], pairs=[{"fg": "paper", "bg": "night", "kind": "text"}]), "palette"),
            (lambda d: d["art"].update(pairs=[]), "pairs"),
            (lambda d: d["art"]["pairs"].append({"fg": "ghost", "bg": "night", "kind": "graphic"}), "not a hex value"),
            (lambda d: d["art"]["assets"].append({"name": "boat"}), "assets"),
            (lambda d: d["art"].update(assets=[]), "assets"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-002", "art", "art-director", text)

    def test_gate_003_slice(self):
        for edit, text in [
            (lambda d: d["build"]["checks"].update(tests="fail"), "checks.tests"),
            (lambda d: d["build"]["checks"].update(build="not run"), "checks.build"),
            (lambda d: d["build"]["checks"].update(console_errors=2), "console_errors"),
            (lambda d: d["build"]["checks"].pop("console_errors"), "console_errors"),
            (lambda d: d["build"].pop("fixed_step_ms"), "fixed_step_ms"),
            (lambda d: d["build"].update(run=""), "build.run"),
            (lambda d: d["build"].update(rubric_hooks=["R1", "R2", "R3"]), "R4"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-003", "slice", "developer", text)

    def test_gate_004_playtest(self):
        def open_major(d):
            d["playtest"]["fixes"][0]["status"] = "open"
        for edit, text in [
            (lambda d: d["playtest"].update(fresh_context=False), "fresh_context"),
            (lambda d: d["playtest"].update(summary=""), "summary"),
            (lambda d: d["build"].update(rev=8), "another build revision"),
            (lambda d: d["playtest"]["rubric_results"].update(R2="fail"), "R2 is fail"),
            (lambda d: d["playtest"]["rubric_results"].pop("R3"), "R3 is not judged"),
            (open_major, "major F1"),
            (lambda d: d.update(playtest={}), "fresh_context"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-004", "playtest", "playtester", text)

    def test_open_minor_fix_does_not_block(self):
        self.assertEqual(SHIPPED["playtest"]["fixes"][1]["status"], "open")
        self.assertEqual(review(SHIPPED)[1], None)

    def test_gate_005_ship(self):
        for edit, text in [
            (lambda d: d["build"].update(frame_ms_p95=21.4), "over the 16.7 ms budget"),
            (lambda d: d["build"].pop("frame_ms_p95"), "frame_ms_p95"),
            (lambda d: d["build"]["accessibility"].update(pause=False), "accessibility.pause"),
            (lambda d: d["build"].pop("accessibility"), "no_colour_only_cues"),
            (lambda d: d["build"]["accessibility"].pop("reduced_motion"), "accessibility.reduced_motion"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-005", "ship", "developer", text)

    def test_gate_002_needs_a_character_and_a_status(self):
        for edit, text in [
            (lambda d: d["art"].pop("characters"), "characters"),
            (lambda d: d["art"].update(characters=[{"name": "Wick"}]), "characters"),
            (lambda d: d["art"]["assets"][0].pop("status"), "status"),
            (lambda d: d["art"]["assets"][0].update(status="done"), "status"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-002", "art", "art-director", text)

    def test_gate_002_needs_an_idle_and_a_reaction_per_character(self):
        for edit, text in [
            (lambda d: d["art"].pop("animations"), "Wick needs an idle animation"),
            (lambda d: d["art"]["animations"].pop(1), "Wick needs an idle animation"),
            (lambda d: d["art"]["animations"][0].update(state="hurt"), "Wick needs an idle animation"),
            (lambda d: d["art"]["animations"][0].update(subject="Reed"), "Wick needs an idle animation"),
            (lambda d: d["art"]["animations"][1].update(status="done"), "planned or final"),
            (lambda d: d["art"]["animations"].append({"subject": "spark"}), "a subject, a state and a status"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-002", "art", "art-director", text)
        extra = changed(lambda d: d["art"]["animations"].append({"subject": "spark", "state": "pop", "status": "final", "file": "x"}))
        self.assertEqual(review(extra)[1], None)

    def test_gate_007_no_planned_animation_ships(self):
        for edit, text in [
            (lambda d: d["art"]["animations"][0].update(status="planned"), "Wick idle is planned but not in the game yet"),
            (lambda d: d["art"]["animations"][1].pop("file"), "Wick hurt is final but names no file"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-007", "motion", "art-director", text)

    def test_gate_007_checks_that_animation_files_exist(self):
        root = str(SKILL / "assets")
        missing = changed(lambda d: d["art"]["animations"][1].update(file="art/nowhere.svg"))
        findings, open_gate, passed = gate.review(missing, 5, root)
        self.assertEqual((open_gate["gate"], open_gate["next_role"]), ("motion", "art-director"))
        self.assertIn("not in the project", findings[0]["message"])
        self.assertEqual(passed, ["concept", "art", "slice", "playtest", "assets"])
        self.assertEqual(gate.review(missing, 5)[1], None)

    @staticmethod
    def with_levels(data):
        data["design"]["levels"] = [
            {"id": "1", "teaches": "steering", "mechanics": ["steer", "reed"]},
            {"id": "2", "teaches": "collecting under pressure", "mechanics": ["steer", "reed", "spark"]},
            {"id": "3", "teaches": "reading a current", "mechanics": ["steer", "reed", "current"]},
        ]
        data["build"]["level_checks"] = {
            "1": {"idle": "lost", "skilled": "won", "effort": 0},
            "2": {"idle": "lost", "skilled": "won", "effort": 1},
            "3": {"idle": "lost", "skilled": "won", "effort": 2},
        }
        data["playtest"]["levels_played"] = ["1", "2", "3"]

    def leveled(self, edit):
        def both(data):
            self.with_levels(data)
            edit(data)
        return both

    def test_levels_are_optional_and_a_sound_set_passes(self):
        self.assertNotIn("levels", SHIPPED["design"])
        self.assertEqual(review(changed(self.with_levels))[1], None)

    def test_gate_001_levels_teach_one_new_mechanic_at_a_time(self):
        for edit, text in [
            (lambda d: d["design"]["levels"][2].update(mechanics=["steer", "reed", "current", "fog"]), "adds 2 new mechanics at once (current, fog)"),
            (lambda d: d["design"]["levels"][1].pop("teaches"), "level 2 needs its own id and what it teaches"),
            (lambda d: d["design"]["levels"][1].update(id="1"), "needs its own id"),
            (lambda d: d["design"]["levels"][0].update(mechanics=[]), "level 1 lists no mechanics"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(self.leveled(edit), "GAME-GATE-001", "concept", "designer", text)
        first = changed(self.leveled(lambda d: d["design"]["levels"][0].update(mechanics=["steer", "reed", "spark", "current"])))
        self.assertEqual(review(first)[1], None)

    def test_gate_003_every_level_is_proved_by_scripted_players(self):
        for edit, text in [
            (lambda d: d["build"]["level_checks"]["2"].update(idle="won"), "level 2 is not lost by a scripted player that does nothing"),
            (lambda d: d["build"]["level_checks"]["3"].update(skilled="lost"), "level 3 is not won by a scripted skilled player"),
            (lambda d: d["build"]["level_checks"].pop("1"), "level 1 is not won"),
            (lambda d: d["build"].pop("level_checks"), "level 3 is not lost"),
            (lambda d: d["build"]["level_checks"]["3"].update(effort=-1), "difficulty does not rise"),
            (lambda d: d["build"]["level_checks"]["1"].pop("effort"), "numeric effort"),
            (lambda d: d["build"]["level_checks"]["3"].update(effort=True), "numeric effort"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(self.leveled(edit), "GAME-GATE-003", "slice", "developer", text)
        dip = changed(self.leveled(lambda d: d["build"]["level_checks"]["2"].update(effort=0)))
        self.assertEqual(review(dip)[1], None)

    def test_gate_004_first_and_last_level_were_played(self):
        for edit, text in [
            (lambda d: d["playtest"].update(levels_played=["1", "2"]), "level 3 was not played"),
            (lambda d: d["playtest"].pop("levels_played"), "level 1 was not played"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(self.leveled(edit), "GAME-GATE-004", "playtest", "playtester", text)
        ends = changed(self.leveled(lambda d: d["playtest"].update(levels_played=["3", "1"])))
        self.assertEqual(review(ends)[1], None)

    def test_levels_of_the_wrong_type_do_not_crash(self):
        junk = changed(lambda d: (d["design"].update(levels=["x", 3, {"id": 1}]), d["build"].update(level_checks=[1]), d["playtest"].update(levels_played="all")))
        self.assertEqual(review(junk)[1], "concept")

    def test_gate_006_no_placeholder_ships(self):
        for edit, text in [
            (lambda d: d["art"]["assets"][1].update(status="placeholder"), "spark is still a placeholder"),
            (lambda d: d["art"]["assets"][1].pop("file"), "names no file"),
        ]:
            with self.subTest(text=text):
                self.assert_opens(edit, "GAME-GATE-006", "assets", "art-director", text)

    def test_gate_006_checks_that_asset_files_exist(self):
        root = str(SKILL / "assets")
        self.assertEqual(gate.review(SHIPPED, 5, root)[1], None)
        missing = changed(lambda d: d["art"]["assets"][0].update(file="art/nowhere.svg"))
        findings, open_gate, passed = gate.review(missing, 5, root)
        self.assertEqual(open_gate["gate"], "assets")
        self.assertIn("not in the project", findings[0]["message"])
        self.assertEqual(passed, ["concept", "art", "slice", "playtest"])
        self.assertEqual(gate.review(missing, 5)[1], None)
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder) / "studio.json"
            state.write_text(json.dumps(SHIPPED), encoding="utf-8")
            self.assertEqual(cli(str(state)).returncode, 1)
            self.assertEqual(cli(str(state), "--no-files").returncode, 0)

    def test_only_the_first_open_gate_is_reported(self):
        def break_two(d):
            d["design"]["cut_list"] = []
            d["build"]["checks"]["tests"] = "fail"
        ids, open_gate, _, _ = review(changed(break_two))
        self.assertEqual((ids, open_gate), ({"GAME-GATE-001"}, "concept"))

    def test_own_001_change_by_another_role(self):
        ids, open_gate, _, findings = review(changed(lambda d: d["changes"].append({"what": "design.rubric", "by": "developer"})))
        self.assertEqual((ids, open_gate), ({"GAME-OWN-001"}, None))
        self.assertIn("designer", findings[0]["message"])
        ids, _, _, _ = review(changed(lambda d: d["changes"].append({"what": "art.palette", "by": "art-director"})))
        self.assertEqual(ids, set())

    def test_loop_001_round_limit_only_while_a_gate_is_open(self):
        def stuck(d):
            d["round"] = 6
            d["playtest"]["rubric_results"]["R1"] = "fail"
        ids, _, _, findings = review(changed(stuck))
        self.assertEqual(ids, {"GAME-GATE-004", "GAME-LOOP-001"})
        self.assertEqual([f["severity"] for f in findings if f["id"] == "GAME-LOOP-001"], ["medium"])
        self.assertEqual(review(changed(stuck), max_rounds=6)[0], {"GAME-GATE-004"})
        self.assertEqual(review(changed(lambda d: d.update(round=9)))[0], set())


class ContrastTests(unittest.TestCase):
    def test_known_ratios(self):
        self.assertEqual(gate.contrast("#000000", "#FFFFFF"), 21.0)
        self.assertEqual(gate.contrast("#FFFFFF", "#000000"), 21.0)
        self.assertEqual(gate.contrast("#777777", "#FFFFFF"), 4.48)
        self.assertEqual(gate.contrast("767676", "#ffffff"), 4.54)
        self.assertEqual(gate.contrast("#123456", "#123456"), 1.0)

    def test_bad_colours(self):
        for value in ("#FFFF", "#FFFFF", "red", None, 12, "#GGGGGG"):
            self.assertIsNone(gate.contrast(value, "#000000"))


class CliTests(unittest.TestCase):
    def test_samples_and_exit_codes(self):
        shipped = cli(str(SKILL / "assets" / "studio-shipped.json"))
        self.assertEqual(shipped.returncode, 0)
        report = json.loads(shipped.stdout)
        self.assertTrue(report["ready_to_ship"])
        self.assertEqual(report["passed"], ["concept", "art", "slice", "playtest", "assets", "motion", "ship"])
        progress = cli(str(SKILL / "assets" / "studio-in-progress.json"))
        self.assertEqual(progress.returncode, 1)
        report = json.loads(progress.stdout)
        self.assertEqual((report["open_gate"], report["next_role"], report["passed"]), ("art", "art-director", ["concept"]))
        self.assertEqual({f["id"] for f in report["findings"]}, {"GAME-GATE-002", "GAME-OWN-001"})
        self.assertIn("1.98", progress.stdout)
        self.assertEqual(progress.stdout, cli(str(SKILL / "assets" / "studio-in-progress.json")).stdout)
        self.assertTrue(progress.stdout.startswith('{\n  "tool"'))

    def test_fail_on_none_and_stdin(self):
        text = (SKILL / "assets" / "studio-in-progress.json").read_text(encoding="utf-8")
        self.assertEqual(cli("-", "--fail-on", "none", stdin=text).returncode, 0)
        self.assertEqual(cli("-", stdin=text).returncode, 1)

    def test_unusable_input_exits_2(self):
        for text in ("", "not json", "[1, 2]"):
            with self.subTest(text=text):
                result = cli("-", stdin=text)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", json.loads(result.stdout))
        self.assertEqual(cli(str(SKILL / "assets" / "missing.json")).returncode, 2)
        self.assertEqual(cli("-", "--max-rounds", "0", stdin="{}").returncode, 2)

    def test_empty_project_starts_at_the_concept_gate(self):
        result = cli("-", stdin="{}")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["next_role"], "designer")

    def test_wrong_types_do_not_crash(self):
        junk = {"design": [], "art": "x", "build": 3, "playtest": None, "changes": "no", "round": "two"}
        self.assertEqual(cli("-", stdin=json.dumps(junk)).returncode, 1)
        nested = changed(lambda d: d["art"].update(palette=["x", 1, None], pairs=[1, "y"], assets="z"))
        self.assertEqual(cli("-", stdin=json.dumps(nested)).returncode, 1)

    def test_bom_is_accepted(self):
        sample = (SKILL / "assets" / "studio-shipped.json").read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "studio.json"
            path.write_bytes(b"\xef\xbb\xbf" + sample)
            result = cli(str(path), "--no-files")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(cli("-", "--no-files", stdin="﻿" + sample.decode("utf-8")).returncode, 0)

    def test_deeply_nested_json_is_unusable_input(self):
        result = cli("-", stdin="[" * 100000 + "]" * 100000)
        self.assertEqual(result.returncode, 2, result.stderr[-300:])
        self.assertIn("error", json.loads(result.stdout))

    def run_beside_art(self, edit, *args):
        data = changed(edit)
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "art").mkdir()
            for source in (SKILL / "assets" / "art").iterdir():
                (Path(folder) / "art" / source.name).write_bytes(source.read_bytes())
            path = Path(folder) / "studio.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            result = cli(str(path), *args)
        return result, json.loads(result.stdout)

    def test_unedited_copy_beside_its_art_passes(self):
        result, report = self.run_beside_art(lambda d: None)
        self.assertEqual((result.returncode, report["ready_to_ship"]), (0, True))

    def test_file_names_that_cannot_be_in_the_project(self):
        for name in ("a" * 5000, "/etc/hosts", "../" * 12 + "etc/hosts", "art/../../outside.svg", "bad\x00name"):
            for part in ("assets", "animations"):
                with self.subTest(name=name[:20], part=part):
                    result, report = self.run_beside_art(lambda d: d["art"][part][0].update(file=name))
                    self.assertEqual(result.returncode, 1, result.stderr[-300:])
                    self.assertFalse(report["ready_to_ship"])
                    self.assertTrue(any("not in the project" in f["message"] for f in report["findings"]))

    def test_playtest_needs_a_recorded_build_revision(self):
        def drop(data):
            data["build"].pop("rev", None)
            data["playtest"].pop("build_rev", None)
        ids, open_gate, _, findings = review(changed(drop))
        self.assertEqual((ids, open_gate), ({"GAME-GATE-004"}, "playtest"))
        self.assertTrue(any("revision" in f["message"] for f in findings))

    def test_numbers_must_be_real_numbers(self):
        nan = float("nan")
        for edit, name in [
            (lambda d: d["build"].update(frame_ms_p95=nan), "ship"),
            (lambda d: d["build"].update(frame_budget_ms=float("inf")), "ship"),
            (lambda d: d["build"].update(frame_ms_p95=True), "ship"),
            (lambda d: d["build"].update(fixed_step_ms=True), "slice"),
            (lambda d: d["build"].update(fixed_step_ms=nan), "slice"),
            (lambda d: d["build"]["checks"].update(console_errors=False), "slice"),
        ]:
            with self.subTest(gate=name):
                self.assertEqual(review(changed(edit))[1], name)

    def test_text_kind_is_not_case_sensitive(self):
        def weak_text(data):
            data["art"]["palette"] += [{"name": "weak", "hex": "#6A7A8A"}, {"name": "deep", "hex": "#0B1D2E"}]
            data["art"]["pairs"].append({"fg": "weak", "bg": "deep", "kind": "Text"})
        ratio = gate.contrast("#6A7A8A", "#0B1D2E")
        self.assertTrue(3.0 <= ratio < 4.5, ratio)
        self.assertEqual(review(changed(weak_text))[1], "art")

    def test_three_digit_hex_colours(self):
        self.assertEqual(gate.contrast("#FFF", "#000"), 21.0)
        self.assertEqual(gate.contrast("fff", "#000000"), 21.0)
        self.assertIsNone(gate.contrast("#FFFF", "#000"))

    def test_ready_to_ship_is_never_true_with_a_high_finding(self):
        data = changed(lambda d: d.update(changes=[{"what": "design.pillars", "by": "developer"}]))
        result = cli("-", "--fail-on", "none", stdin=json.dumps(data))
        report = json.loads(result.stdout)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(report["open_gate"], None)
        self.assertFalse(report["ready_to_ship"])

    def test_skill_md_sample_commands_and_exit_codes(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        commands = re.findall(r"^(python3 scripts/\S+\.py[^#\n]*?)\s+# exit (\d)\s*$", text, re.MULTILINE)
        self.assertEqual(len(commands), 2)
        for command, expected in commands:
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, *shlex.split(command)[1:]], cwd=SKILL, capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, int(expected), result.stderr)

    def test_help_and_no_banned_imports(self):
        self.assertIn("--fail-on", cli("--help").stdout)
        for node in ast.walk(ast.parse(SCRIPT.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                self.assertFalse({alias.name for alias in node.names} & BANNED)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, BANNED)


if __name__ == "__main__":
    unittest.main()


class HugeNumberTests(unittest.TestCase):
    def test_an_integer_too_large_for_a_float_is_not_a_measurement(self):
        self.assertFalse(gate.number(10 ** 400))
        self.assertTrue(gate.number(16.7))


class AssetLocationTests(unittest.TestCase):
    def test_a_symlinked_art_folder_inside_the_project_counts(self):
        with tempfile.TemporaryDirectory() as temp:
            shared = Path(temp) / "shared" / "art"
            shared.mkdir(parents=True)
            (shared / "hero.svg").write_text("<svg/>", encoding="utf-8")
            project = Path(temp) / "proj"
            project.mkdir()
            (project / "art").symlink_to(shared, target_is_directory=True)
            self.assertTrue(gate.in_project(project, "art/hero.svg"))

    def test_a_file_that_exists_outside_the_project_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "proj"
            (project / "art").mkdir(parents=True)
            outside = Path(temp) / "outside.svg"
            outside.write_text("<svg/>", encoding="utf-8")
            self.assertTrue(outside.is_file())
            for name in ("../outside.svg", "art/../../outside.svg", str(outside), "", "art"):
                self.assertFalse(gate.in_project(project, name), name)

