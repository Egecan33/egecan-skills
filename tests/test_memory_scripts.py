"""Tests for memory-bloat-triage/scripts/mem_snapshot.py.

Every check id has a failing control (reported) and a passing control (not
reported). Tiers, parsing, masking, CLI exit codes and the SKILL.md sample
command are covered as well.
"""

import ast
import importlib.util
import json
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "memory-bloat-triage"
SCRIPT = SKILL / "scripts" / "mem_snapshot.py"
BANNED = {"subprocess", "socket", "ssl", "urllib.request", "http.client", "asyncio", "multiprocessing", "ctypes",
          "shutil", "tempfile", "webbrowser"}
HEADER = "  PID  PPID    RSS     ELAPSED TTY      COMMAND\n"

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("mem_snapshot", SCRIPT)
mem = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mem)


def ps(*rows):
    """rows: (pid, ppid, rss_mb, etime, tty, command)"""
    lines = [f"{pid:>5} {ppid:>5} {int(size * 1024):>8} {etime:>11} {tty:<8} {command}"
             for pid, ppid, size, etime, tty, command in rows]
    return HEADER + "    1     0  20000 30-00:00:00 ??       /sbin/launchd\n" + "\n".join(lines) + "\n"


def report(*snapshots, system="", **options):
    defaults = dict(top=10, growth_mb=100, growth_pct=20, orphan_hours=12, duplicates=3, big_mb=4096, swap_pct=50,
                    available_pct=10)
    defaults.update(options)
    namespace = mem.argparse.Namespace(**defaults)
    return mem.analyze([mem.parse_ps(text, "test") for text in snapshots], system, namespace)


def ids(result):
    return {finding["id"] for finding in result["findings"]}


def tier(result, pid):
    return next((item["tier"] for item in result["stop_plan"] if item["pid"] == pid), None)


def cli(*args, stdin=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, capture_output=True, text=True, timeout=60)


SHELL = (900, 800, 5, "01:00:00", "ttys001", "-zsh")
VM_LOW = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 1000.\nPages active: 500000.\n"
          "Pages inactive: 20000.\nPages speculative: 100.\nPages wired down: 200000.\nPages purgeable: 100.\n"
          "Pages occupied by compressor: 200000.\n")
VM_FINE = VM_LOW.replace("Pages free: 1000.", "Pages free: 400000.")
SWAP_FULL = "vm.swapusage: total = 9216.00M  used = 8000.00M  free = 1216.00M  (encrypted)\n"
SWAP_EMPTY = "vm.swapusage: total = 9216.00M  used = 100.00M  free = 9116.00M  (encrypted)\n"


class ControlTests(unittest.TestCase):
    def test_every_documented_check_has_controls_below(self):
        documented = set(re.findall(r"MEM-[A-Z]+-\d{3}", mem.__doc__))
        tested = set(re.findall(r"MEM-[A-Z]+-\d{3}", Path(__file__).read_text(encoding="utf-8")))
        self.assertEqual(documented - tested, set())

    def test_001_growth_in_every_snapshot_is_high(self):
        grow = [ps(SHELL, (50, 900, size, "00:10:00", "ttys001", "/opt/py/bin/python3 /srv/train.py")) for size in (900, 1500, 2300)]
        result = report(*grow)
        finding = next(f for f in result["findings"] if f["id"] == "MEM-PROC-001")
        self.assertEqual(finding["severity"], "high")
        self.assertEqual(tier(result, 50), "ask")
        flat = [ps(SHELL, (50, 900, 900, "00:10:00", "ttys001", "/opt/py/bin/python3 /srv/train.py"))] * 3
        self.assertNotIn("MEM-PROC-001", ids(report(*flat)))

    def test_001_two_snapshots_are_medium_and_sawtooth_is_low(self):
        row = lambda size: ps(SHELL, (50, 900, size, "00:10:00", "ttys001", "/opt/py/bin/python3 /srv/train.py"))
        two = report(row(900), row(1500))
        self.assertEqual([f["severity"] for f in two["findings"] if f["id"] == "MEM-PROC-001"], ["medium"])
        saw = report(row(900), row(2000), row(1400))
        self.assertEqual([f["severity"] for f in saw["findings"] if f["id"] == "MEM-PROC-001"], ["low"])

    def test_001_pid_reused_by_another_program_is_not_growth(self):
        first = ps(SHELL, (50, 900, 100, "00:10:00", "ttys001", "/opt/py/bin/python3 /srv/a.py"))
        second = ps(SHELL, (50, 900, 900, "00:00:05", "ttys001", "/opt/node/bin/node /srv/b.js"))
        self.assertNotIn("MEM-PROC-001", ids(report(first, second)))

    def test_002_pipe_helper_without_parent_is_auto(self):
        helper = "/opt/node/bin/node /opt/ts/typescript-language-server --stdio"
        orphan = report(ps(SHELL, (60, 1, 200, "20:00:00", "??", helper)))
        self.assertIn("MEM-PROC-002", ids(orphan))
        self.assertEqual(tier(orphan, 60), "auto")
        dead_parent = report(ps(SHELL, (60, 4444, 200, "20:00:00", "??", helper)))
        self.assertEqual(tier(dead_parent, 60), "auto")
        owned = report(ps(SHELL, (60, 900, 200, "20:00:00", "??", helper)))
        self.assertNotIn("MEM-PROC-002", ids(owned))
        self.assertIsNone(tier(owned, 60))

    def test_003_old_dev_process_without_terminal_is_ask(self):
        server = "/opt/node/bin/node /srv/shop/node_modules/.bin/next dev"
        old = report(ps(SHELL, (70, 1, 300, "2-00:00:00", "??", server)))
        self.assertIn("MEM-PROC-003", ids(old))
        self.assertEqual(tier(old, 70), "ask")
        young = report(ps(SHELL, (70, 1, 300, "01:00:00", "??", server)))
        self.assertNotIn("MEM-PROC-003", ids(young))
        attached = report(ps(SHELL, (70, 900, 300, "2-00:00:00", "ttys001", server)))
        self.assertNotIn("MEM-PROC-003", ids(attached))

    def test_004_duplicate_command_lines(self):
        worker = "/opt/py/bin/python3 /srv/worker.py --queue reports"
        three = report(ps(SHELL, *[(80 + i, 900, 120, "01:00:00", "ttys001", worker) for i in range(3)]))
        self.assertIn("MEM-PROC-004", ids(three))
        self.assertEqual({tier(three, 80 + i) for i in range(3)}, {"ask"})
        two = report(ps(SHELL, *[(80 + i, 900, 120, "01:00:00", "ttys001", worker) for i in range(2)]))
        self.assertNotIn("MEM-PROC-004", ids(two))

    def test_005_one_big_process(self):
        big = report(ps(SHELL, (90, 900, 5000, "01:00:00", "ttys001", "/opt/app/render --scene 4")))
        self.assertIn("MEM-PROC-005", ids(big))
        self.assertEqual(tier(big, 90), "ask")
        small = report(ps(SHELL, (90, 900, 500, "01:00:00", "ttys001", "/opt/app/render --scene 4")))
        self.assertNotIn("MEM-PROC-005", ids(small))

    def test_sys_001_swap_is_high_only_with_little_memory_available(self):
        base = ps(SHELL)
        both = report(base, system=VM_LOW + SWAP_FULL)
        self.assertEqual([f["severity"] for f in both["findings"] if f["id"] == "MEM-SYS-001"], ["high"])
        swap_only = report(base, system=VM_FINE + SWAP_FULL)
        self.assertEqual([f["severity"] for f in swap_only["findings"] if f["id"] == "MEM-SYS-001"], ["medium"])
        self.assertNotIn("MEM-SYS-001", ids(report(base, system=VM_FINE + SWAP_EMPTY)))

    def test_sys_002_available_memory_from_vm_stat_and_meminfo(self):
        base = ps(SHELL)
        self.assertIn("MEM-SYS-002", ids(report(base, system=VM_LOW)))
        self.assertNotIn("MEM-SYS-002", ids(report(base, system=VM_FINE)))
        linux_low = "MemTotal: 16000000 kB\nMemAvailable: 800000 kB\nSwapTotal: 4000000 kB\nSwapFree: 500000 kB\n"
        low = report(base, system=linux_low)
        self.assertEqual(ids(low), {"MEM-SYS-001", "MEM-SYS-002"})
        self.assertNotIn("MEM-SYS-002", ids(report(base, system=linux_low.replace("800000", "8000000"))))


class TierTests(unittest.TestCase):
    def test_system_and_data_processes_are_never_offered_for_stopping(self):
        rows = ps(SHELL, (20, 1, 6000, "9-00:00:00", "??", "/System/Library/CoreServices/WindowServer -daemon"),
                  (21, 1, 6000, "9-00:00:00", "??", "/opt/pg/bin/postgres -D /srv/pgdata"),
                  (22, 1, 100, "9-00:00:00", "??", "/usr/libexec/logd"))
        result = report(rows)
        self.assertEqual((tier(result, 20), tier(result, 21)), ("never", "never"))
        self.assertIsNone(tier(result, 22), "small system processes are left out of the plan")
        for item in result["stop_plan"]:
            self.assertIsNone(item["stop"])
        self.assertEqual(result["reclaimable_mb"], {"auto": 0, "ask": 0})

    def test_plan_is_ordered_auto_ask_never_and_carries_a_confirm_step(self):
        rows = ps(SHELL, (20, 1, 6000, "9-00:00:00", "??", "/opt/pg/bin/postgres -D /srv/pgdata"),
                  (60, 1, 200, "20:00:00", "??", "/opt/tools/rust-analyzer"),
                  (70, 1, 300, "2-00:00:00", "??", "/opt/node/bin/node /srv/server.js"))
        plan = report(rows)["stop_plan"]
        self.assertEqual([item["tier"] for item in plan], ["auto", "ask", "never"])
        self.assertEqual(plan[0]["confirm"], "ps -p 60 -o pid=,command=")
        self.assertEqual(plan[0]["stop"], "kill -TERM 60")

    def test_helpers_are_grouped_under_their_application(self):
        rows = ps(SHELL, (30, 1, 400, "01:00:00", "??", "/Applications/Editor.app/Contents/MacOS/Editor"),
                  (31, 30, 600, "01:00:00", "??",
                   "/Applications/Editor.app/Contents/Frameworks/Editor Helper (Renderer).app/Contents/MacOS/Editor Helper (Renderer) --type=renderer"))
        top = report(rows)["top_groups"][0]
        self.assertEqual((top["group"], top["processes"], top["rss_mb"]), ("Editor", 2, 1000.0))

    def test_secrets_in_command_lines_are_masked(self):
        rows = ps(SHELL, (95, 900, 5000, "01:00:00", "ttys001", "/opt/node/bin/node /srv/api.js --api-key=EXAMPLEVALUE"))
        text = json.dumps(report(rows))
        self.assertNotIn("EXAMPLEVALUE", text)
        self.assertIn("--api-key=***", text)

    def test_url_passwords_and_authorization_tokens_are_masked(self):
        at = "@"
        command = ("/opt/tools/node/bin/node /srv/api/server.js --password PWONE --db postgres://app:PWTWO" + at
                   + "db.internal/x -H \"Authorization: Bearer TOK.THREE.X\" --token=PWFOUR"
                   + " --header 'authorization: Basic PWFIVE' --proxy http://user:PWSIX" + at + "proxy.internal:8080")
        rows = ps(SHELL, *[(4000 + n, 1, 5000, "2-00:00:00", "??", command) for n in range(3)])
        text = json.dumps(report(rows), ensure_ascii=False)
        for secret in ("PWONE", "PWTWO", "TOK.THREE.X", "PWFOUR", "PWFIVE", "PWSIX"):
            self.assertNotIn(secret, text)
        self.assertIn("postgres://app:***" + at + "db.internal/x", text)
        self.assertIn("Authorization: ***", text)
        self.assertIn("MEM-PROC-004", text)

    def test_urls_without_a_password_are_left_alone(self):
        command = "/opt/node/bin/node /srv/api.js --origin https://app.internal:8443/path --time 10:30"
        shown = mem.shown(command)
        self.assertEqual(shown, command)

    def test_framework_python_is_a_developer_runtime(self):
        command = ("/opt/homebrew/Cellar/python@3.12/3.12.4/Frameworks/Python.framework/Versions/3.12/Resources/"
                   "Python.app/Contents/MacOS/Python /srv/jobs/worker.py")
        result = report(ps(SHELL, *[(4000 + n, 1, 300, "2-00:00:00", "??", command) for n in range(3)]))
        self.assertLessEqual({"MEM-PROC-003", "MEM-PROC-004"}, ids(result))
        self.assertEqual(tier(result, 4000), "ask")

    def test_runtime_under_a_folder_with_a_space(self):
        command = "/opt/tools/app/Application Support/bin/node /srv/x.js"
        self.assertEqual(mem.executable(command), "/opt/tools/app/Application Support/bin/node")
        result = report(ps(SHELL, (6000, 1, 100, "2-00:00:00", "??", command)))
        self.assertIn("MEM-PROC-003", ids(result))
        self.assertIn("node", [g["group"] for g in result["top_groups"]])

    def test_a_space_does_not_turn_an_argument_into_the_program(self):
        for command, expected in [("/usr/bin/vim notes/go", "/usr/bin/vim"), ("/bin/sh /srv/tools/node", "/bin/sh"),
                                  ("/usr/bin/env node /srv/x.js", "/usr/bin/env"), ("/usr/bin/ruby -e node", "/usr/bin/ruby"),
                                  ("/opt/a b/c d/bin/python3.12 run.py", "/opt/a b/c d/bin/python3.12")]:
            with self.subTest(command=command):
                self.assertEqual(mem.executable(command), expected)

    def test_an_argument_that_ends_in_a_runtime_name_is_not_the_program(self):
        # These start outside a bin folder, so they reach the folder-with-a-space rule.
        for command, expected in [("/opt/backup/sync.sh data/node", "/opt/backup/sync.sh"),
                                  ("/srv/ci/run-tests.sh tests/python", "/srv/ci/run-tests.sh"),
                                  ("/srv/proj/gradlew test src/main/java", "/srv/proj/gradlew"),
                                  ("/opt/x/runner notes/go", "/opt/x/runner")]:
            with self.subTest(command=command):
                self.assertEqual(mem.executable(command), expected)
        rows = ps(SHELL, (6100, 1, 100, "2-00:00:00", "??", "/opt/backup/sync.sh data/node"))
        result = report(rows)
        self.assertNotIn("MEM-PROC-003", ids(result))
        self.assertNotIn("node", [g["group"] for g in result["top_groups"]])

    def test_authorization_is_masked_whatever_the_scheme(self):
        cases = [
            ('/usr/bin/curl -H "Authorization: ApiKey KEYONE" https://api.internal/x', "KEYONE"),
            ("/usr/bin/curl -H 'Authorization: SSWS KEYTWO' https://api.internal/x", "KEYTWO"),
            ("/usr/bin/curl -H Authorization: AWS4-HMAC-SHA256 Credential=KEYTHREE/x, Signature=KEYFOUR "
             "https://api.internal/x", "KEYTHREE"),
            ("/usr/bin/curl -H Authorization: Custom KEYFIVE -o out.json", "KEYFIVE"),
            ("/opt/node/bin/node srv.js --authorization=Scheme KEYSIX", "KEYSIX"),
        ]
        for command, secret in cases:
            with self.subTest(command=command):
                shown = mem.shown(command)
                self.assertNotIn(secret, shown)
                self.assertIn("***", shown)
        self.assertNotIn("KEYFOUR", mem.shown(cases[2][0]))
        self.assertIn("https://api.internal/x", mem.shown(cases[0][0]))
        self.assertIn("https://api.internal/x", mem.shown(cases[2][0]))
        self.assertIn("-o out.json", mem.shown(cases[3][0]))

    def test_url_passwords_with_a_slash_or_an_at_sign_are_masked(self):
        at = "@"
        for command, secret, kept in [
            ("/opt/w/bin/worker amqp://app:Zk9/aB+cd3==" + at + "rabbit:5672/", "Zk9/aB+cd3==", "amqp://app:***" + at + "rabbit:5672/"),
            ("/opt/w/bin/worker postgres://app:p" + at + "ssw0rd" + at + "db.internal/x", "ssw0rd", "postgres://app:***" + at + "db.internal/x"),
            ("/opt/w/bin/worker redis://:PWSEVEN" + at + "cache.internal:6379/0?db=a" + at + "b", "PWSEVEN", "redis://:***" + at + "cache.internal:6379/0?db=a" + at + "b"),
        ]:
            with self.subTest(command=command):
                shown = mem.shown(command)
                self.assertNotIn(secret, shown)
                self.assertIn(kept, shown)

    def test_text_that_only_looks_like_a_url_password_is_left_alone(self):
        at = "@"
        for command in ["/usr/bin/skopeo copy docker://nginx:1.25" + at + "sha256:abcd dir:/srv/out",
                        "/usr/bin/curl https://api.internal:443?email=bob" + at + "mail.internal",
                        "/usr/bin/curl http://host.internal:8080/users/a" + at + "b",
                        "/usr/bin/curl https://api.internal:8443/path#frag" + at + "x"]:
            with self.subTest(command=command):
                self.assertEqual(mem.shown(command), command)


class ParsingAndCliTests(unittest.TestCase):
    def test_bom_is_accepted(self):
        sample = (SKILL / "assets" / "ps-3.txt").read_bytes()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ps.txt"
            path.write_bytes(b"\xef\xbb\xbf" + sample)
            self.assertNotEqual(cli(str(path)).returncode, 2)
        self.assertNotEqual(cli("-", stdin="\ufeff" + sample.decode("utf-8")).returncode, 2)

    def test_system_file_with_nothing_recognisable_is_noted(self):
        rows = ps(SHELL)
        for junk in ("", "{\"a\": 1}\n", "\x00\x01 binary"):
            with self.subTest(junk=junk), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "system.txt"
                path.write_text(junk, encoding="utf-8")
                result = cli("-", "--system", str(path), stdin=rows)
                data = json.loads(result.stdout)
                self.assertEqual(data["system"], {})
                self.assertTrue(any("--system" in note for note in data["notes"]), data.get("notes"))
        good = json.loads(cli(str(SKILL / "assets" / "ps-3.txt"), "--system", str(SKILL / "assets" / "system.txt")).stdout)
        self.assertEqual(good["notes"], [])
        self.assertEqual(json.loads(cli("-", stdin=rows).stdout)["notes"], [])

    def test_elapsed_formats(self):
        self.assertEqual(mem.seconds_of("05:07"), 307)
        self.assertEqual(mem.seconds_of("02:00:00"), 7200)
        self.assertEqual(mem.seconds_of("3-01:00:00"), 3 * 86400 + 3600)
        self.assertIsNone(mem.seconds_of("soon"))

    def test_linux_header_and_malformed_rows(self):
        text = "    PID    PPID   RSS     ELAPSED TT       CMD\n      1       0  9000  5-00:00:00 ?        /sbin/init\nbroken line\n"
        rows = mem.parse_ps(text, "linux")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["command"], "/sbin/init")

    def test_unusable_input_exits_2(self):
        for text in ("", "no header here\n1 2 3\n", HEADER):
            with self.subTest(text=text):
                result = cli("-", stdin=text)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", json.loads(result.stdout))
        self.assertEqual(cli(str(SKILL / "assets" / "missing.txt")).returncode, 2)

    def test_exit_codes_and_fail_on(self):
        sample = [str(SKILL / "assets" / f"ps-{n}.txt") for n in (1, 2, 3)]
        self.assertEqual(cli(sample[0]).returncode, 0)
        self.assertEqual(cli(sample[0], "--fail-on", "medium").returncode, 1)
        self.assertEqual(cli(*sample, "--fail-on", "none").returncode, 0)
        first = cli(*sample)
        self.assertEqual(first.returncode, 1)
        self.assertEqual(first.stdout, cli(*sample).stdout)
        self.assertTrue(first.stdout.startswith('{\n  "tool"'))

    def test_sample_shows_what_the_skill_says(self):
        assets = SKILL / "assets"
        result = json.loads(cli(*[str(assets / f"ps-{n}.txt") for n in (1, 2, 3)], "--system", str(assets / "system.txt")).stdout)
        self.assertEqual(ids(result), {"MEM-PROC-001", "MEM-PROC-002", "MEM-PROC-003", "MEM-PROC-004", "MEM-SYS-001", "MEM-SYS-002"})
        tiers = [item["tier"] for item in result["stop_plan"]]
        self.assertEqual((tiers.count("auto"), tiers.count("ask")), (2, 5))
        self.assertNotIn("EXAMPLEVALUE", json.dumps(result))

    def test_skill_md_sample_command_and_exit_code(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        commands = re.findall(r"^(python3 scripts/\S+\.py[^#\n]*?)\s+# exit (\d)\s*$", text, re.MULTILINE)
        self.assertEqual(len(commands), 1)
        for command, expected in commands:
            result = subprocess.run([sys.executable, *shlex.split(command)[1:]], cwd=SKILL, capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, int(expected), result.stderr)

    def test_help_and_no_banned_imports(self):
        self.assertIn("--fail-on", cli("--help").stdout)
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.assertFalse({alias.name for alias in node.names} & BANNED)
            elif isinstance(node, ast.ImportFrom):
                self.assertNotIn(node.module, BANNED)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                self.fail("mem_snapshot must not use os")

    def test_script_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, str(SCRIPT), str(SKILL / "assets" / "ps-1.txt")], cwd=folder,
                           capture_output=True, text=True, timeout=60)
            self.assertEqual(list(Path(folder).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
