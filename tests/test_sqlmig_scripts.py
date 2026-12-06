"""Tests for the sql-migration-review script.

Every check id has a failing control (the id is reported) and a passing
control (it is not). The lexer is exercised with comments, strings, dollar
quotes and line endings, CLI exit codes are covered, and every sample
command shown in SKILL.md is run and compared with the exit code written
next to it.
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
SKILL = ROOT / "skills" / "sql-migration-review"
SCRIPT = SKILL / "scripts" / "migration_lint.py"
BANNED_IMPORTS = {
    "subprocess", "socket", "ssl", "urllib.request", "http.client", "ftplib", "smtplib", "telnetlib",
    "asyncio", "multiprocessing", "ctypes", "shutil", "tempfile", "webbrowser",
}


def load(name, path):
    # Keep the skill folders free of __pycache__: they are copied as they are.
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


migration_lint = load("sqlmig_migration_lint", SCRIPT)
validate_package = load("sqlmig_validate_package", ROOT / "scripts" / "validate_package.py")


def ids(findings):
    return {item["id"] for item in findings}


def short(sql):
    """The three-digit check numbers reported for `sql`."""
    return {item["id"][-3:] for item in migration_lint.lint(sql)}


def lines(sql):
    return [(item["id"][-3:], item["where"]) for item in migration_lint.lint(sql)]


def documented_ids(module):
    return set(re.findall(r"OPS-[A-Z0-9]+-\d{3}", module.__doc__))


def run_cli(*args, stdin=None, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=cwd,
                          capture_output=True, text=True, timeout=60)


T = "SET lock_timeout = '5s';\n"  # keeps OPS-MIG-012 out of controls that are about something else
GOOD_SAMPLE = (SKILL / "assets" / "migration.good.sql").read_text(encoding="utf-8")
BAD_SAMPLE = (SKILL / "assets" / "migration.bad.sql").read_text(encoding="utf-8")
CONTROLS = {
    "OPS-MIG-001": (T + "CREATE INDEX orders_a_idx ON orders (a);",
                    T + "CREATE INDEX CONCURRENTLY orders_a_idx ON orders (a);"),
    "OPS-MIG-002": ("BEGIN;\nCREATE INDEX CONCURRENTLY orders_a_idx ON orders (a);\nCOMMIT;",
                    "BEGIN;\nSELECT 1;\nCOMMIT;\nCREATE INDEX CONCURRENTLY orders_a_idx ON orders (a);"),
    "OPS-MIG-003": (T + "ALTER TABLE orders ADD COLUMN token uuid DEFAULT gen_random_uuid();",
                    T + "ALTER TABLE orders ADD COLUMN created timestamptz NOT NULL DEFAULT now();"),
    "OPS-MIG-004": (T + "ALTER TABLE orders ADD COLUMN region text NOT NULL;",
                    T + "ALTER TABLE orders ADD COLUMN region text NOT NULL DEFAULT 'unknown';"),
    "OPS-MIG-005": (T + "ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL;",
                    T + "ALTER TABLE orders ADD CONSTRAINT c CHECK (customer_id IS NOT NULL) NOT VALID;\n"
                        "ALTER TABLE orders VALIDATE CONSTRAINT c;\n"
                        "ALTER TABLE orders ALTER COLUMN customer_id SET NOT NULL;"),
    "OPS-MIG-006": (T + "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (customer_id) REFERENCES customers (id);",
                    T + "ALTER TABLE orders ADD CONSTRAINT fk FOREIGN KEY (customer_id) REFERENCES customers (id)\n"
                        "    NOT VALID;"),
    "OPS-MIG-007": (T + "BEGIN;\nALTER TABLE orders ADD CONSTRAINT c CHECK (total >= 0) NOT VALID;\n"
                        "ALTER TABLE orders VALIDATE CONSTRAINT c;\nCOMMIT;",
                    T + "ALTER TABLE orders ADD CONSTRAINT c CHECK (total >= 0) NOT VALID;\n"
                        "ALTER TABLE orders VALIDATE CONSTRAINT c;"),
    "OPS-MIG-008": (T + "ALTER TABLE orders ADD CONSTRAINT orders_ref_key UNIQUE (reference);",
                    T + "ALTER TABLE orders ADD CONSTRAINT orders_ref_key UNIQUE USING INDEX orders_ref_idx;"),
    "OPS-MIG-009": (T + "ALTER TABLE orders ALTER COLUMN total TYPE bigint;",
                    T + "ALTER TABLE orders ALTER COLUMN total SET DEFAULT 0;"),
    "OPS-MIG-010": (T + "ALTER TABLE orders DROP COLUMN legacy_note;",
                    T + "ALTER TABLE orders DROP CONSTRAINT IF EXISTS orders_old_check;"),
    "OPS-MIG-011": (T + "ALTER TABLE orders RENAME COLUMN state TO status;",
                    T + "ALTER TABLE orders RENAME CONSTRAINT orders_a TO orders_b;"),
    "OPS-MIG-012": ("ALTER TABLE orders ADD COLUMN note text;",
                    T + "ALTER TABLE orders ADD COLUMN note text;"),
    "OPS-MIG-013": ("UPDATE orders SET region = 'unknown';",
                    "UPDATE orders SET region = 'unknown' WHERE id BETWEEN 1 AND 1000;"),
    "OPS-MIG-014": ("VACUUM FULL orders;", "VACUUM (ANALYZE) orders;"),
    "OPS-MIG-015": ("REINDEX TABLE orders;", "REINDEX TABLE CONCURRENTLY orders;"),
    "OPS-MIG-016": (T + "TRUNCATE order_events;",
                    T + "CREATE TEMP TABLE staging (id bigint);\nTRUNCATE staging;"),
    "OPS-MIG-017": (T + "DROP INDEX orders_old_idx;", T + "DROP INDEX CONCURRENTLY orders_old_idx;"),
}


class ControlTests(unittest.TestCase):
    def test_controls_for_every_check(self):
        self.assertEqual(set(CONTROLS), documented_ids(migration_lint), "every documented check id needs a control pair")
        for check, (bad, good) in sorted(CONTROLS.items()):
            with self.subTest(check=check, control="failing"):
                self.assertIn(check, ids(migration_lint.lint(bad)))
            with self.subTest(check=check, control="passing"):
                self.assertNotIn(check, ids(migration_lint.lint(good)))

    def test_finding_shape(self):
        findings = migration_lint.lint(BAD_SAMPLE)
        self.assertTrue(findings)
        for item in findings:
            self.assertEqual(set(item), {"id", "severity", "where", "message", "fix"})
            self.assertIn(item["severity"], {"high", "medium", "low", "info"})
            self.assertRegex(item["where"], r"^line \d+$")
            self.assertTrue(item["message"] and item["fix"])

    def test_samples(self):
        self.assertEqual(migration_lint.lint(GOOD_SAMPLE), [])
        self.assertEqual(ids(migration_lint.lint(BAD_SAMPLE)), documented_ids(migration_lint))

    def test_findings_are_sorted_by_line(self):
        numbers = [int(item["where"].split()[1]) for item in migration_lint.lint(BAD_SAMPLE)]
        self.assertEqual(numbers, sorted(numbers))


class LexerTests(unittest.TestCase):
    """Text that only looks like a statement must not be reported; real statements keep their line."""

    def assert_cases(self, cases):
        for label, sql, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(short(sql), expected)

    def test_comments(self):
        self.assert_cases([
            ("line comment", T + "-- DROP TABLE users;\nSELECT 1;", set()),
            ("nested block comment", T + "/* outer /* DROP TABLE a; */ TRUNCATE b; */ SELECT 1;", set()),
            ("apostrophe in a comment", T + "-- don't\nTRUNCATE t; /* it's */", {"016"}),
            ("dollar quote opener in a comment", T + "-- $$\nTRUNCATE t;", {"016"}),
            ("unterminated block comment", T + "SELECT 1; /* DROP TABLE t;", set()),
        ])

    def test_strings_containing_keywords(self):
        self.assert_cases([
            ("statement text in a string", T + "INSERT INTO log (msg) VALUES ('CREATE INDEX i ON t (a); DROP TABLE t;');", set()),
            ("semicolon in a string", T + "SELECT 'a;b';\nTRUNCATE t;", {"016"}),
            ("doubled quote", T + "SELECT 'it''s; DROP TABLE t';", set()),
            ("escape string", T + "SELECT E'a\\'; DROP TABLE t; --';\nSELECT 1;", set()),
            ("backslash ends a standard string", T + "SELECT 'a\\'; DROP TABLE t;", {"010"}),
            ("unicode and national prefixes", T + "SELECT U&'d\\0061; DROP TABLE t', N'x; TRUNCATE y';", set()),
            ("comment text in a string", T + "SELECT '-- not a comment'; TRUNCATE t;", {"016"}),
            ("WHERE only inside a string", "UPDATE t SET a = 'WHERE';", {"013"}),
            ("NOT VALID only inside a string", T + "ALTER TABLE t ADD CONSTRAINT c CHECK (state <> 'NOT VALID');", {"006"}),
            ("comment on", "COMMENT ON COLUMN t.a IS 'DROP COLUMN soon; TRUNCATE';", set()),
            ("quoted identifiers", T + 'ALTER TABLE "drop column" ADD COLUMN "truncate" int;', set()),
            ("index named with a keyword", T + 'CREATE INDEX "on" ON t (a);', {"001"}),
        ])

    def test_dollar_quotes(self):
        self.assert_cases([
            ("DO body is not analysed", T + "DO $$ BEGIN EXECUTE 'DROP TABLE x'; UPDATE t SET a = 1; END $$;", set()),
            ("tagged body holding $$", T + "CREATE FUNCTION f() RETURNS void AS $fn$ BEGIN PERFORM $$;DROP TABLE t;$$; "
                                           "END $fn$ LANGUAGE plpgsql;\nCREATE INDEX i ON t (a);", {"001"}),
            ("BEGIN inside a body opens no transaction", "DO $$ BEGIN NULL; END $$;\nCREATE INDEX CONCURRENTLY i ON t (a);", set()),
            ("dollar inside an identifier", T + "SELECT a$b$ FROM t; TRUNCATE x;", {"016"}),
            ("positional parameter", T + "PREPARE p AS SELECT $1; TRUNCATE x;", {"016"}),
        ])

    def test_line_numbers(self):
        self.assertEqual(lines("/* a\n b */\n-- c\n\nCREATE INDEX i\n  ON t (a);"), [("001", "line 5"), ("012", "line 5")])
        self.assertEqual(lines(T + "SELECT 'a\nb\nc';\n/* x\n y */ TRUNCATE t;"), [("016", "line 6")])
        self.assertEqual(lines(T + "DO $x$\nBEGIN\n NULL;\nEND\n$x$;\nTRUNCATE t;"), [("016", "line 7")])
        self.assertEqual(
            lines(T + "ALTER TABLE t\n  ADD COLUMN a int,\n  ADD COLUMN b float DEFAULT random(),\n  DROP COLUMN c;"),
            [("003", "line 4"), ("010", "line 5")])

    def test_line_endings_and_bom(self):
        self.assertEqual(lines("SET lock_timeout = '5s';\r\n-- c\r\nCREATE INDEX i\r\n ON t (a);\r\n"), [("001", "line 3")])
        self.assertEqual(lines("SET lock_timeout='1s';\r-- x\rTRUNCATE t;\r"), [("016", "line 3")])
        self.assertEqual(lines("\ufeffSET lock_timeout='1s';\nTRUNCATE t;"), [("016", "line 2")])
        self.assertEqual(short(T + "DROP TABLE t"), {"010"}, "a last statement without a semicolon still counts")
        self.assertEqual(short("set LOCK_TIMEOUT to '2s';\ncreate   UNIQUE  index\tI on T(a);"), {"001"})

    def test_empty_input_is_unusable(self):
        for text in ("", "  \n\t\n", "-- only a comment\n/* and another */\n", "\\set ON_ERROR_STOP on\n"):
            with self.subTest(text=text):
                with self.assertRaises(migration_lint.InputError):
                    migration_lint.lint(text)

    def test_psql_and_copy_data(self):
        self.assert_cases([
            ("meta-command lines", "\\set ON_ERROR_STOP on\n\\timing\nSET lock_timeout='5s';\nCREATE INDEX i ON t (a);", {"001"}),
            ("gexec ends a statement", "SELECT 'x' \\gexec\nTRUNCATE t;", {"012", "016"}),
            ("inline COPY data", T + "COPY t (a) FROM stdin;\n1; DROP TABLE x;\nTRUNCATE y;\n\\.\nTRUNCATE z;", {"016"}),
            ("psql variables", T + "ALTER TABLE :\"tbl\" ADD COLUMN a int; SELECT :'v';", set()),
        ])
        self.assertEqual(lines(T + "COPY t (a) FROM stdin;\n1\n2\n\\.\nTRUNCATE z;"), [("016", "line 6")])

    def test_semicolons_that_do_not_end_a_statement(self):
        self.assert_cases([
            ("BEGIN ATOMIC body", T + "CREATE FUNCTION f() RETURNS int LANGUAGE sql BEGIN ATOMIC SELECT 1; "
                                      "SELECT CASE WHEN true THEN 1 ELSE 2 END; END;\n"
                                      "CREATE INDEX CONCURRENTLY i ON t (a);", set()),
            ("BEGIN ATOMIC update", T + "CREATE PROCEDURE p() LANGUAGE sql BEGIN ATOMIC UPDATE t SET a = 1; END;", set()),
            ("rule body in parentheses", T + "CREATE RULE r AS ON UPDATE TO t DO ALSO (UPDATE u SET a = 1; DELETE FROM v);", set()),
            ("documented limit: an unbalanced parenthesis hides the rest", T + "SELECT (1;\nDROP TABLE t;", set()),
        ])

    def test_malformed_statements_do_not_crash(self):
        for sql in ("ALTER TABLE;", "ALTER TABLE t ADD;", "ALTER TABLE t DROP;", "ALTER TABLE t RENAME;", "CREATE;",
                    "CREATE INDEX;", "DROP TABLE;", "DROP INDEX;", "UPDATE;", "DELETE;", "REINDEX;", "VACUUM;",
                    "SET;", "SET lock_timeout;", "TRUNCATE;", "WITH;", "ALTER TABLE t ALTER;", "$", "'", '"', "$$",
                    "(", ")", "E'", "SELECT set_config('lock_timeout'"):
            with self.subTest(sql=sql):
                self.assertIsInstance(migration_lint.lint(sql), list)
        self.assertEqual(short(T + "ALTER TABLE t DROP; ALTER TABLE t RENAME;"), set())


class RuleTests(unittest.TestCase):
    """Regression tests from adversarial inputs: false positives matter as much as misses."""

    def assert_cases(self, cases):
        for label, sql, expected in cases:
            with self.subTest(case=label):
                self.assertEqual(short(sql), expected)

    def test_tables_created_in_the_file_are_new(self):
        self.assert_cases([
            ("index and constraint", "CREATE TABLE t (id int);\nCREATE INDEX i ON t (id);\n"
                                     "ALTER TABLE t ADD CONSTRAINT u UNIQUE (id);", set()),
            ("schema-less reference", "CREATE TABLE app.t (id int);\nCREATE INDEX i ON t (id);", set()),
            ("other schema is another table", "CREATE TABLE a.t (id int);\nCREATE INDEX i ON b.t (id);", {"001", "012"}),
            ("created after the index", "CREATE INDEX i ON t (id);\nCREATE TABLE t (id int);", {"001", "012"}),
            ("renamed new table", "CREATE TABLE t_new (id int);\nALTER TABLE t_new RENAME TO t2;\nCREATE INDEX i ON t2 (id);", set()),
            ("dump style", "CREATE TABLE public.t (\n id integer NOT NULL\n);\nALTER TABLE ONLY public.t\n"
                           "    ADD CONSTRAINT t_pkey PRIMARY KEY (id);\nCREATE INDEX i ON public.t USING btree (id);\n"
                           "ALTER TABLE ONLY public.t ADD CONSTRAINT fk FOREIGN KEY (id) REFERENCES public.u(id);", set()),
            ("like and if not exists", "CREATE TABLE IF NOT EXISTS n (LIKE o INCLUDING ALL);\nALTER TABLE n ADD PRIMARY KEY (id);", set()),
            ("materialized view", "CREATE MATERIALIZED VIEW mv AS SELECT 1 AS a;\nCREATE UNIQUE INDEX mv_a ON mv (a);", set()),
            ("update and truncate", "CREATE TABLE t (a int);\nUPDATE t SET a = 1;\nTRUNCATE t;", set()),
            ("drop of old and new", "CREATE TABLE a (x int);\nDROP TABLE a, b;", {"010", "012"}),
            ("index made here", "CREATE INDEX CONCURRENTLY i ON t (a);\nDROP INDEX i;", set()),
        ])

    def test_index_forms(self):
        self.assert_cases([
            ("concurrently without a transaction", "CREATE INDEX CONCURRENTLY i ON t (a);", set()),
            ("partitioned parent", T + "CREATE INDEX i ON ONLY parent (a);", set()),
            ("unnamed index", T + "CREATE INDEX ON t (a);", {"001"}),
            ("if not exists", T + "CREATE UNIQUE INDEX IF NOT EXISTS i ON t USING btree (lower(a)) WHERE b IS NULL;", {"001"}),
            ("alter index rename", T + "ALTER INDEX i RENAME TO j;", set()),
            ("drop concurrently", "DROP INDEX CONCURRENTLY IF EXISTS i;", set()),
        ])

    def test_transaction_tracking(self):
        self.assert_cases([
            ("rollback to savepoint stays inside", "BEGIN; SAVEPOINT s; ROLLBACK TO SAVEPOINT s; DROP INDEX CONCURRENTLY i; COMMIT;", {"002"}),
            ("start transaction and end", "START TRANSACTION;\nREINDEX INDEX CONCURRENTLY i;\nEND;", {"002"}),
            ("commit and chain", "BEGIN; COMMIT AND CHAIN; CREATE INDEX CONCURRENTLY i ON t (a); COMMIT;", {"002"}),
            ("after rollback", "BEGIN; ROLLBACK; CREATE INDEX CONCURRENTLY i ON t (a);", set()),
            ("commit prepared changes nothing", "COMMIT PREPARED 'x'; CREATE INDEX CONCURRENTLY i ON t (a);", set()),
            ("vacuum in a transaction", "BEGIN; VACUUM t; COMMIT;", {"002"}),
            ("BEGIN in a comment", "-- BEGIN;\nCREATE INDEX CONCURRENTLY i ON t (a);", set()),
        ])

    def test_add_column(self):
        self.assert_cases([
            ("constant default", T + "ALTER TABLE t ADD COLUMN a int NOT NULL DEFAULT 0;", set()),
            ("current_timestamp", T + "ALTER TABLE t ADD COLUMN a timestamptz DEFAULT CURRENT_TIMESTAMP;", set()),
            ("schema-qualified volatile", T + "ALTER TABLE t ADD COLUMN a uuid DEFAULT public.gen_random_uuid();", {"003"}),
            ("volatile name only in a string", T + "ALTER TABLE t ADD COLUMN a text DEFAULT 'random()';", set()),
            ("type modifiers are not calls", T + "ALTER TABLE t ADD COLUMN a numeric(10,2) DEFAULT 0::numeric(10,2), "
                                                 "ADD b varchar(5) DEFAULT CAST('x' AS varchar(5));", set()),
            ("identity", T + "ALTER TABLE t ADD COLUMN a bigint GENERATED BY DEFAULT AS IDENTITY;", {"003"}),
            ("serial", T + "ALTER TABLE t ADD COLUMN id bigserial;", {"003"}),
            ("stored generated", T + "ALTER TABLE t ADD COLUMN a int GENERATED ALWAYS AS (b + 1) STORED NOT NULL;", {"003"}),
            ("virtual generated", T + "ALTER TABLE t ADD COLUMN a int GENERATED ALWAYS AS (b * 2) VIRTUAL;", set()),
            ("not null without COLUMN", T + "ALTER TABLE t ADD a int NOT NULL;", {"004"}),
            ("explicit null", T + "ALTER TABLE t ADD COLUMN IF NOT EXISTS a int NULL;", set()),
            ("not null inside the default", T + "ALTER TABLE t ADD COLUMN a bool DEFAULT (1 IS NOT NULL);", set()),
            ("column check after default", T + "ALTER TABLE t ADD COLUMN a int DEFAULT 5 CHECK (a > 0);", set()),
            ("column called type", T + "ALTER TABLE t ADD COLUMN type text; ALTER TABLE t ALTER COLUMN type SET DEFAULT 'x';", set()),
        ])
        unknown = migration_lint.lint(T + "ALTER TABLE t ADD COLUMN a int DEFAULT app.next_code();")
        self.assertEqual([(item["id"], item["severity"]) for item in unknown], [("OPS-MIG-003", "low")])

    def test_constraints(self):
        self.assert_cases([
            ("unvalidated proof", T + "ALTER TABLE t ADD CONSTRAINT c CHECK (a IS NOT NULL) NOT VALID;\n"
                                      "ALTER TABLE t ALTER a SET NOT NULL;", {"005"}),
            ("proof for another column", T + "ALTER TABLE t ADD CONSTRAINT c CHECK (b IS NOT NULL) NOT VALID;\n"
                                             "ALTER TABLE t VALIDATE CONSTRAINT c;\nALTER TABLE t ALTER a SET NOT NULL;", {"005"}),
            ("drop not null and defaults", T + "ALTER TABLE t ALTER COLUMN a DROP NOT NULL, ALTER COLUMN a DROP DEFAULT, "
                                               "ALTER a SET DEFAULT 3;", set()),
            ("not-null constraint", T + "ALTER TABLE t ADD CONSTRAINT n NOT NULL a;", {"005"}),
            ("not-null constraint not valid", T + "ALTER TABLE t ADD CONSTRAINT n NOT NULL a NOT VALID;", set()),
            ("check on if exists only", T + "ALTER TABLE IF EXISTS ONLY public.t ADD CONSTRAINT c CHECK (a > 0);", {"006"}),
            ("not enforced check", T + "ALTER TABLE t ADD CONSTRAINT c CHECK (a > 0) NOT ENFORCED;", set()),
            ("validate in the same statement", T + "ALTER TABLE t ADD CONSTRAINT c CHECK (a > 0) NOT VALID, VALIDATE CONSTRAINT c;", {"007"}),
            ("validate after commit", T + "BEGIN;\nALTER TABLE t ADD CONSTRAINT c CHECK (a > 0) NOT VALID;\nCOMMIT;\n"
                                          "ALTER TABLE t VALIDATE CONSTRAINT c;", set()),
            ("using index tablespace is not using index", T + "ALTER TABLE t ADD CONSTRAINT u UNIQUE (a) USING INDEX TABLESPACE fast;", {"008"}),
            ("primary key using index", T + "ALTER TABLE t ADD CONSTRAINT p PRIMARY KEY USING INDEX p_idx;", set()),
            ("plain primary key", T + "ALTER TABLE t ADD PRIMARY KEY (id);", {"008"}),
            ("set data type with using", T + "ALTER TABLE t ALTER a SET DATA TYPE text USING a::text;", {"009"}),
            ("drop column forms", T + "ALTER TABLE t DROP a, DROP COLUMN IF EXISTS b CASCADE;", {"010"}),
            ("rename column without COLUMN", T + "ALTER TABLE t RENAME a TO b;", {"011"}),
            ("rename table", T + "ALTER TABLE t RENAME TO u;", {"011"}),
            ("cluster on is not CLUSTER", T + "ALTER TABLE t CLUSTER ON i;", set()),
        ])

    def test_type_change_severity(self):
        def severity(sql):
            return [item["severity"] for item in migration_lint.lint(T + sql) if item["id"] == "OPS-MIG-009"]
        self.assertEqual(severity("ALTER TABLE t ALTER COLUMN a TYPE text;"), ["medium"])
        self.assertEqual(severity('ALTER TABLE t ALTER COLUMN a TYPE text COLLATE "C";'), ["high"])
        self.assertEqual(severity("ALTER TABLE t ALTER COLUMN a SET DATA TYPE varchar(20);"), ["medium"])
        self.assertEqual(severity("ALTER TABLE t ALTER COLUMN a TYPE bigint;"), ["high"])

    def test_lock_timeout(self):
        self.assert_cases([
            ("zero disables it", "SET lock_timeout = 0;\nALTER TABLE t ADD COLUMN a int;", {"012"}),
            ("zero with a unit", "SET lock_timeout = '0ms';\nALTER TABLE t ADD COLUMN a int;", {"012"}),
            ("default disables it", "SET lock_timeout TO DEFAULT;\nALTER TABLE t ADD COLUMN a int;", {"012"}),
            ("set_config", "SELECT set_config('lock_timeout', '3s', false);\nALTER TABLE t ADD COLUMN a int;", set()),
            ("set after the statement", "ALTER TABLE t ADD COLUMN a int;\nSET lock_timeout = '5s';", {"012"}),
            ("local ends with its transaction", "BEGIN;\nSET LOCAL lock_timeout = '5s';\nALTER TABLE t ADD COLUMN a int;\nCOMMIT;\n"
                                                "ALTER TABLE t ADD COLUMN b int;", {"012"}),
            ("local without a visible transaction is accepted", "SET LOCAL lock_timeout = '2s';\nALTER TABLE t ADD COLUMN a int;", set()),
            ("statement_timeout is another setting", "SET statement_timeout = '5s';\nALTER TABLE t ADD COLUMN a int;", {"012"}),
            ("reset", "SET lock_timeout = '2s';\nRESET lock_timeout;\nALTER TABLE t ADD COLUMN a int;", {"012"}),
            ("validate alone needs no strong lock", "ALTER TABLE t VALIDATE CONSTRAINT c;", set()),
            ("concurrent index needs none", "CREATE INDEX CONCURRENTLY i ON t (a);", set()),
        ])
        twice = migration_lint.lint("ALTER TABLE t ADD COLUMN a int;\nALTER TABLE t ADD COLUMN b int;")
        self.assertEqual([item["where"] for item in twice if item["id"] == "OPS-MIG-012"], ["line 1"])

    def test_update_and_delete(self):
        self.assert_cases([
            ("where only in a subquery", "UPDATE t SET a = (SELECT max(b) FROM u WHERE u.x = 1);", {"013"}),
            ("delete without where", "DELETE FROM t;", {"013"}),
            ("delete using where", "DELETE FROM ONLY t USING u WHERE t.id = u.id;", set()),
            ("upsert", "INSERT INTO t (id) VALUES (1) ON CONFLICT (id) DO UPDATE SET a = 1;", set()),
            ("data-modifying cte", "WITH gone AS (DELETE FROM t RETURNING *) INSERT INTO archive SELECT * FROM gone;", {"013"}),
            ("cte feeding an update with where", "WITH x AS (SELECT id FROM u WHERE a) UPDATE t SET a = 1 FROM x WHERE t.id = x.id;", set()),
            ("trigger definition", T + "CREATE TRIGGER trg AFTER UPDATE ON t FOR EACH ROW EXECUTE FUNCTION f();", set()),
            ("select for update", "SELECT * FROM t FOR UPDATE;", set()),
            ("grant", "GRANT UPDATE, DELETE ON t TO r;", set()),
        ])

    def test_maintenance_commands(self):
        self.assert_cases([
            ("vacuum full in parentheses", "VACUUM (FULL, VERBOSE) t;", {"014"}),
            ("vacuum full switched off", "VACUUM (FULL false, ANALYZE) t;", set()),
            ("cluster", "CLUSTER t USING i;", {"014"}),
            ("repack", "REPACK t;", {"014"}),
            ("repack concurrently", "REPACK (CONCURRENTLY) t;", set()),
            ("reindex option list", "REINDEX (CONCURRENTLY, VERBOSE) INDEX i;", set()),
            ("reindex system has no concurrent form", "REINDEX SYSTEM db;", set()),
            ("truncate list", T + "TRUNCATE TABLE ONLY a, b RESTART IDENTITY CASCADE;", {"016"}),
        ])


    def test_more_adversarial_inputs(self):
        self.assert_cases([
            ("quoted name keeps its case", 'CREATE TABLE "T" (a int);\nCREATE INDEX ON T (a);', {"001", "012"}),
            ("quoted name with a space", 'create table "My Table" (a int);\ncreate index on "My Table" (a);', set()),
            ("vacuum full in a transaction", "BEGIN; VACUUM FULL t; COMMIT;", {"002", "014"}),
            ("reindex with concurrently off", "REINDEX (VERBOSE, CONCURRENTLY false) TABLE t;", {"015"}),
            ("role setting is not the session", "ALTER ROLE app SET lock_timeout = '1s';\nDROP TABLE t;", {"010", "012"}),
            ("set session", "SET SESSION lock_timeout TO 3000;\nDROP TABLE t;", {"010"}),
            ("begin with options", "BEGIN ISOLATION LEVEL SERIALIZABLE; CREATE INDEX CONCURRENTLY i ON t (a); COMMIT;", {"002"}),
            ("abort ends the transaction", "BEGIN; ABORT; DROP INDEX CONCURRENTLY i;", set()),
            ("foreign key from a new table", "CREATE TABLE n (id int);\nALTER TABLE n ADD FOREIGN KEY (id) REFERENCES old (id);", set()),
            ("volatile call nested in the default", T + "ALTER TABLE t ADD COLUMN a text DEFAULT concat('a', random()::text);", {"003"}),
            ("stable call nested in the default", T + "ALTER TABLE t ADD COLUMN a timestamptz DEFAULT timezone('utc', now());", set()),
            ("identity that is also not null", T + "ALTER TABLE t ADD COLUMN a int GENERATED BY DEFAULT AS IDENTITY NOT NULL;", {"003"}),
            ("where only in a comment", "UPDATE t SET a = 1 -- WHERE x\n;", {"013"}),
            ("cte with where, outer delete without", "WITH m AS (UPDATE x SET a = 1 WHERE b RETURNING *) DELETE FROM y;", {"013"}),
            ("escaped backslash closes the string", T + "SELECT E'\\\\'; TRUNCATE t;", {"016"}),
            ("operators and regex text", T + "SELECT a->>'x', b #>> '{a,b}', c @> '[1]'::jsonb FROM t WHERE e !~* '^--'; TRUNCATE z;", {"016"}),
            ("comment opener in a string", T + "SELECT '/*'; TRUNCATE t; SELECT '*/';", {"016"}),
            ("other drops are out of scope", T + "DROP VIEW v; DROP SCHEMA s CASCADE; DROP FUNCTION f();", set()),
            ("truncate of a new and an old table", "CREATE TABLE n (a int);\n" + T + "TRUNCATE n, old;", {"016"}),
        ])


class TrialRegressionTests(unittest.TestCase):
    """Defects found by running the script on 42 real migrations from nine public repositories."""

    GO = '{{ index .Options "Namespace" }}'

    def test_placeholder_schema_tracks_tables_created_in_the_file(self):
        for schema in (":s", ':"s"', ":'s'", self.GO, "${schema}", "%(schema)s", "<%= schema %>"):
            with self.subTest(schema=schema):
                sql = f"create table {schema}.t (id int); create index i on {schema}.t (id);"
                self.assertEqual(short(sql), set())
        self.assertEqual(short("create table s.t (id int); create index i on s.t (id);"), set())

    def test_statements_on_placeholder_names_are_checked_like_plain_names(self):
        cases = [
            ("alter table :s.jobs rename to j2;", {"011", "012"}),
            (f"alter table {self.GO}.t drop column c;", {"010", "012"}),
            ("alter table :s.jobs alter column a type int2; drop table :s.old;", {"009", "010", "012"}),
            (f"drop index if exists {self.GO}.i;", {"012", "017"}),
            ("update :s.jobs set a = 1;", {"013"}),
            ("create index i on :s.jobs (a);", {"001", "012"}),
            ("delete from ${schema}.jobs;", {"013"}),
            ("truncate %(schema)s.jobs;", {"012", "016"}),
        ]
        for sql, expected in cases:
            with self.subTest(sql=sql):
                self.assertEqual(short(sql), expected)
                plain = sql.replace(self.GO, "s").replace(":s.", "s.").replace("${schema}", "s").replace("%(schema)s", "s")
                self.assertEqual(short(plain), expected, "the plain-name control differs")

    def test_placeholder_glued_to_a_name_is_one_name(self):
        sql = T + "create table {{prefix}}jobs (id int); create index i on {{prefix}}jobs (id);"
        self.assertEqual(short(sql), set())
        sql = T + "create table {{prefix}}jobs (id int); create index i on {{prefix}}users (id);"
        self.assertEqual(short(sql), {"001"})
        message = migration_lint.lint(sql)[0]["message"]
        self.assertIn("{{prefix}}users", message)

    def test_placeholders_do_not_disturb_ordinary_sql(self):
        self.assertEqual(short(T + "select a::int, b[1:2] from t where c = :'value';"), set())
        self.assertEqual(short(T + "create table t (id int);\n{% if x %}\ncreate index i on t (id);\n{% endif %}"), set())
        self.assertEqual(short(T + "update t set a = :v where id = :id;"), set())

    def test_no_message_prints_none(self):
        for sql in ("CREATE INDEX i ON (a);", "ALTER TABLE t ADD COLUMN;", "ALTER TABLE t ADD COLUMN NOT NULL;",
                    "ALTER TABLE t ALTER COLUMN TYPE int;", "ALTER TABLE t ALTER SET NOT NULL;",
                    "ALTER TABLE (x) DROP COLUMN c;", "ALTER TABLE t ADD NOT NULL;", "DELETE FROM;", "UPDATE (x) SET a = 1;",
                    "CLUSTER;", "VACUUM FULL;", "ALTER TABLE t RENAME TO;", "ALTER TABLE t RENAME COLUMN;"):
            with self.subTest(sql=sql):
                for item in migration_lint.lint(sql):
                    self.assertNotRegex(item["message"] + item["fix"], r"\bNone\b")
        found = migration_lint.lint("CREATE INDEX i ON (a);")
        self.assertIn("001", {item["id"][-3:] for item in found})
        self.assertIn("a table whose name could not be read", found[0]["message"] + found[1]["message"])

    def test_bounded_varchar_and_numeric_targets_are_medium(self):
        def found(sql):
            return [(item["severity"], item["message"]) for item in migration_lint.lint(T + sql)
                    if item["id"] == "OPS-MIG-009"]
        for target in ("varchar(64)", "character varying(64)", "numeric(12, 2)", "numeric(12)", "decimal(12, 2)"):
            with self.subTest(target=target):
                (severity, message), = found(f"ALTER TABLE t ALTER COLUMN c TYPE {target};")
                self.assertEqual(severity, "medium")
                self.assertIn("9.2", message)
                self.assertIn("old type", message)
        self.assertEqual(found("ALTER TABLE t ALTER COLUMN c TYPE varchar(64) USING c::varchar(64);")[0][0], "high")
        self.assertEqual(found("ALTER TABLE t ALTER COLUMN c TYPE char(64);")[0][0], "high")
        self.assertEqual(found("ALTER TABLE t ALTER COLUMN c TYPE integer;")[0][0], "high")

    def test_assume_transaction(self):
        sql = T + "CREATE INDEX CONCURRENTLY i ON t (a);"
        self.assertEqual(short(sql), set())
        self.assertEqual({item["id"][-3:] for item in migration_lint.lint(sql, assume_transaction=True)}, {"002"})
        escaped = "COMMIT;\n" + sql
        self.assertEqual(migration_lint.lint(escaped, assume_transaction=True), [])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "m.sql"
            path.write_text(sql)
            self.assertEqual(run_cli(str(path)).returncode, 0)
            result = run_cli(str(path), "--assume-transaction")
            self.assertEqual(result.returncode, 1)
            self.assertIn("--assume-transaction", json.loads(result.stdout)["findings"][0]["message"])

    def test_several_files_in_order(self):
        with tempfile.TemporaryDirectory() as folder:
            first, second = Path(folder) / "001.sql", Path(folder) / "002.sql"
            first.write_text(T + "CREATE TABLE jobs (id int);\n")
            second.write_text(T + "CREATE INDEX jobs_id ON jobs (id);\nDROP TABLE old;\n")
            alone = run_cli(str(second))
            self.assertEqual(alone.returncode, 1)
            single = json.loads(alone.stdout)
            self.assertNotIn("files", single)
            self.assertEqual(single["file"], str(second))
            both = run_cli(str(first), str(second))
            self.assertEqual(both.returncode, 0)
            report = json.loads(both.stdout)
            self.assertEqual([item["file"] for item in report["files"]], [str(first), str(second)])
            self.assertEqual([item["summary"]["findings"] for item in report["files"]], [0, 1])
            self.assertEqual(report["files"][1]["findings"][0]["id"], "OPS-MIG-010")
            self.assertEqual(report["summary"]["findings"], 1)
            self.assertEqual(report["summary"]["files"], 2)
            self.assertTrue(any("jobs" in note and "earlier file" in note for note in report["notes"]))
            self.assertEqual(run_cli(str(first), str(second), "--fail-on", "medium").returncode, 1)
            reverse = json.loads(run_cli(str(second), str(first)).stdout)
            self.assertEqual(reverse["files"][0]["summary"]["by_severity"]["high"], 1)
            missing = run_cli(str(first), str(Path(folder) / "nope.sql"))
            self.assertEqual(missing.returncode, 2)
            self.assertIn("nope.sql", json.loads(missing.stdout)["error"])
            self.assertEqual(run_cli("-", "-", stdin=T).returncode, 2)

    def test_validated_check_from_an_earlier_file_counts(self):
        with tempfile.TemporaryDirectory() as folder:
            names = []
            for number, sql in enumerate((
                    "ALTER TABLE t ADD CONSTRAINT c_nn CHECK (c IS NOT NULL) NOT VALID;",
                    "ALTER TABLE t VALIDATE CONSTRAINT c_nn;",
                    "ALTER TABLE t ALTER COLUMN c SET NOT NULL;")):
                path = Path(folder) / f"{number}.sql"
                path.write_text(T + sql + "\n")
                names.append(str(path))
            self.assertEqual(run_cli(*names).returncode, 0)
            self.assertEqual(run_cli(names[2]).returncode, 1)


class CliTests(unittest.TestCase):
    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "good.sql").write_text(GOOD_SAMPLE)
            (folder / "high.sql").write_text(CONTROLS["OPS-MIG-001"][0])
            (folder / "medium.sql").write_text(CONTROLS["OPS-MIG-010"][0])
            (folder / "low.sql").write_text(CONTROLS["OPS-MIG-017"][0])
            (folder / "empty.sql").write_text("")
            (folder / "comments.sql").write_text("-- nothing here\n")
            (folder / "binary.sql").write_bytes(b"\xff\xfe\x00DROP TABLE t;")
            (folder / "crlf.sql").write_bytes(b"SET lock_timeout = '5s';\r\nDROP TABLE t;\r\n")
            self.assertEqual(run_cli(str(folder / "good.sql")).returncode, 0)
            self.assertEqual(run_cli(str(folder / "high.sql")).returncode, 1)
            self.assertEqual(run_cli(str(folder / "medium.sql")).returncode, 0)
            self.assertEqual(run_cli(str(folder / "medium.sql"), "--fail-on", "medium").returncode, 1)
            self.assertEqual(run_cli(str(folder / "low.sql"), "--fail-on", "medium").returncode, 0)
            self.assertEqual(run_cli(str(folder / "low.sql"), "--fail-on", "low").returncode, 1)
            self.assertEqual(run_cli(str(folder / "high.sql"), "--fail-on", "none").returncode, 0)
            for name in ("empty.sql", "comments.sql", "binary.sql", "missing.sql"):
                result = run_cli(str(folder / name))
                self.assertEqual(result.returncode, 2, name)
                self.assertIn("error", json.loads(result.stdout))
                self.assertNotIn("Traceback", result.stderr)
            crlf = json.loads(run_cli(str(folder / "crlf.sql")).stdout)
            self.assertEqual([item["where"] for item in crlf["findings"]], ["line 2"])
            self.assertEqual(run_cli("-", stdin=GOOD_SAMPLE).returncode, 0)
            self.assertEqual(run_cli("-", stdin="").returncode, 2)
            self.assertEqual(run_cli(str(folder / "good.sql"), "--fail-on", "bogus").returncode, 2)

    def test_help_works(self):
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--fail-on", result.stdout)

    def test_output_is_deterministic_indented_json(self):
        sample = SKILL / "assets" / "migration.bad.sql"
        first = run_cli(str(sample)).stdout
        self.assertEqual(first, run_cli(str(sample)).stdout)
        self.assertTrue(first.startswith('{\n  "tool"'))
        report = json.loads(first)
        self.assertEqual(report["summary"]["findings"], len(report["findings"]))
        self.assertEqual(sum(report["summary"]["by_severity"].values()), len(report["findings"]))


class ContractTests(unittest.TestCase):
    def test_no_banned_imports_or_calls(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        self.assertTrue(ast.get_docstring(tree))
        for node in ast.walk(tree):
            with self.subTest(line=getattr(node, "lineno", 0)):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotIn(alias.name, BANNED_IMPORTS)
                        self.assertNotEqual(alias.name.split(".")[0], "os")
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotIn(node.module, BANNED_IMPORTS)
                    self.assertNotEqual((node.module or "").split(".")[0], "os")
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, {"eval", "exec"})
                elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                    self.assertNotIn(node.attr, {"system", "popen", "remove"})

    def test_repository_validator_accepts_the_skill_files(self):
        self.assertEqual(validate_package.check_script(SCRIPT), [])
        self.assertEqual(validate_package.check_skill(SKILL / "SKILL.md"), [])
        for path in sorted(item for item in SKILL.rglob("*") if item.is_file()):
            text = path.read_text(encoding="utf-8")
            for label, pattern in validate_package.PRIVATE:
                with self.subTest(file=path.name, pattern=label):
                    self.assertIsNone(pattern.search(text))
            if path.suffix == ".md":
                self.assertEqual(validate_package.check_links(path, ROOT), [], path.name)

    def test_skill_md_budget_and_shape(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        front, body = validate_package.split_frontmatter(text)
        self.assertEqual([line.split(":")[0] for line in front], ["name", "description"])
        description = front[1].split(": ", 1)[1]
        self.assertLessEqual(len(description.split()), 45)
        self.assertLessEqual(len(description), 320)
        self.assertRegex(description, r"\. Use when .+; not for .+\.$")
        self.assertLessEqual(len(body.split()), 600)
        for heading in ("## Workflow", "## Run it", "## Judgement calls", "## Deliver", "## Boundaries"):
            self.assertIn(heading, body)
        self.assertTrue(body.rstrip().endswith("[references/sources.md](references/sources.md)."))
        for check in documented_ids(migration_lint):
            self.assertIn(f"**{check[-3:]}", body, f"{check} is not explained in SKILL.md")

    def test_sources_file(self):
        text = (SKILL / "references" / "sources.md").read_text(encoding="utf-8")
        self.assertLessEqual(len(text.split()), 900)
        self.assertIn("## Rules of thumb, not sourced", text)
        sourced = text.split("## Rules of thumb, not sourced")[0]
        entries = [line for line in sourced.splitlines() if line.startswith("- ")]
        self.assertTrue(entries)
        for line in entries:
            with self.subTest(source=line[:50]):
                self.assertRegex(line, r"^- \[[^\]]+\]\(https://www\.postgresql\.org/docs/[^)]+\)")
                self.assertTrue(line.endswith("Checked 2026-12-06."))

    def test_skill_md_sample_commands_run_with_documented_exit_codes(self):
        pattern = re.compile(r"^(python3 scripts/\S+\.py[^#\n]*?)\s+# exit (\d)\s*$", re.MULTILINE)
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        commands = pattern.findall(text)
        self.assertEqual(len(commands), 2, "SKILL.md should document the bad and the good sample")
        undocumented = [line for line in text.splitlines()
                        if line.startswith("python3 scripts/") and not pattern.match(line)]
        self.assertEqual(undocumented, [], "a sample command has no documented exit code")
        for command, expected in commands:
            with self.subTest(command=command):
                arguments = shlex.split(command)[1:]
                result = subprocess.run([sys.executable, *arguments], cwd=SKILL,
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(result.returncode, int(expected), result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["summary"]["failed"], expected == "1")

    def test_skill_folder_holds_only_the_expected_files(self):
        found = sorted(str(path.relative_to(SKILL)) for path in SKILL.rglob("*") if path.is_file())
        self.assertEqual(found, ["SKILL.md", "assets/migration.bad.sql", "assets/migration.good.sql",
                                 "references/sources.md", "scripts/migration_lint.py"])


if __name__ == "__main__":
    unittest.main()
