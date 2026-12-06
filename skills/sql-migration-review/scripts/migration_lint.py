#!/usr/bin/env python3
"""Lint one PostgreSQL migration file for locks, rewrites and breaking changes.

Checks
  OPS-MIG-001  CREATE INDEX without CONCURRENTLY on an existing table
  OPS-MIG-002  CREATE/DROP INDEX CONCURRENTLY, REINDEX CONCURRENTLY or VACUUM
               inside an explicit transaction block
  OPS-MIG-003  ADD COLUMN that rewrites the table: volatile DEFAULT, serial,
               identity or stored generated column (low when the DEFAULT
               calls a function this script does not know)
  OPS-MIG-004  ADD COLUMN ... NOT NULL without a DEFAULT
  OPS-MIG-005  SET NOT NULL (or ADD ... NOT NULL column constraint without
               NOT VALID) with no validated CHECK (col IS NOT NULL) in the file
  OPS-MIG-006  ADD FOREIGN KEY or ADD CHECK without NOT VALID
  OPS-MIG-007  VALIDATE CONSTRAINT in the same transaction as its NOT VALID add
  OPS-MIG-008  ADD UNIQUE or ADD PRIMARY KEY that is not USING INDEX
  OPS-MIG-009  ALTER COLUMN ... TYPE
  OPS-MIG-010  DROP COLUMN or DROP TABLE
  OPS-MIG-011  RENAME of a table or a column
  OPS-MIG-012  no lock_timeout set before the first statement that needs a
               strong table lock (reported once)
  OPS-MIG-013  UPDATE or DELETE without WHERE
  OPS-MIG-014  VACUUM FULL, CLUSTER, or REPACK without CONCURRENTLY
  OPS-MIG-015  REINDEX without CONCURRENTLY
  OPS-MIG-016  TRUNCATE
  OPS-MIG-017  DROP INDEX without CONCURRENTLY

A table (or index) created earlier in the same file is treated as new and
empty, so statements on it are not reported.

Parser: a small lexer, not a SQL grammar. It removes `--` comments and
nested `/* */` comments, reads '...' strings (with '' and, for E'...',
backslash escapes), "quoted identifiers", $tag$...$tag$ bodies and psql
backslash lines, splits statements on `;` outside parentheses, keeps
`BEGIN ATOMIC ... END` function bodies and COPY ... FROM stdin data out of
the statement stream, and tracks BEGIN / START TRANSACTION / COMMIT / END /
ROLLBACK / ABORT. Line numbers are those of the reported clause.

Limits: one file at a time and no database connection, so the script
cannot see table sizes, column types, constraints added by an earlier
migration, the server version, or a transaction that the migration tool
wraps around the file. Text inside dollar-quoted bodies and string
literals (DO blocks, functions, EXECUTE) is not analysed. Names are
matched as written, without search_path. Plain strings are read with
standard_conforming_strings on. psql `\\if` branches are all read. The
volatile-function list is short and fixed. Column constraints inside ADD
COLUMN (REFERENCES, UNIQUE, CHECK), ATTACH PARTITION, SET TABLESPACE,
SET LOGGED and EXCLUDE constraints are not checked. An unbalanced
parenthesis or unterminated quote swallows the rest of the file.

Exit codes: 0 nothing at or above --fail-on, 1 findings at or above it,
2 unusable input.
"""

import argparse
import json
import re
import sys

SEVERITIES = ["info", "low", "medium", "high"]
WORD = re.compile(r"[A-Za-z_\u0080-\U0010ffff][A-Za-z0-9_$\u0080-\U0010ffff]*")
NUMBER = re.compile(r"\d[\d_]*(?:\.\d*)?(?:[eE][+-]?\d+)?")
DOLLAR_TAG = re.compile(r"\$(?:[A-Za-z_\u0080-\U0010ffff][A-Za-z0-9_\u0080-\U0010ffff]*)?\$")
ZERO = re.compile(r"\s*0+(?:\.0*)?\s*[a-z]*\s*\Z", re.IGNORECASE)
SERIAL_TYPES = {"smallserial", "serial", "bigserial", "serial2", "serial4", "serial8"}
VOLATILE = {
    "random", "random_normal", "setseed", "clock_timestamp", "timeofday", "nextval", "currval", "lastval", "setval",
    "gen_random_uuid", "uuidv4", "uuidv7", "uuid_generate_v1", "uuid_generate_v1mc", "uuid_generate_v4",
    "gen_random_bytes", "txid_current", "pg_current_xact_id",
}
NOT_VOLATILE = {
    "now", "transaction_timestamp", "statement_timestamp", "current_setting", "to_timestamp", "to_date", "to_char",
    "to_number", "date_trunc", "date_part", "extract", "age", "make_date", "make_time", "make_timestamp",
    "make_timestamptz", "make_interval", "timezone", "lower", "upper", "initcap", "md5", "concat", "concat_ws",
    "length", "char_length", "repeat", "lpad", "rpad", "trim", "btrim", "ltrim", "rtrim", "replace", "substring",
    "substr", "position", "left", "right", "format", "encode", "decode", "abs", "round", "floor", "ceil", "ceiling",
    "trunc", "mod", "power", "sqrt", "coalesce", "nullif", "greatest", "least", "array", "row", "cast",
    "array_fill", "string_to_array", "array_to_string", "jsonb_build_object", "jsonb_build_array",
    "json_build_object", "json_build_array", "to_jsonb", "to_json", "int4range", "int8range", "numrange",
    "tsrange", "tstzrange", "daterange", "point", "numeric", "decimal", "varchar", "char", "character", "text",
    "bit", "varbit", "float", "interval", "time", "timetz", "timestamp", "timestamptz",
}
DEFAULT_STOP = {"not", "null", "constraint", "check", "unique", "primary", "references", "generated",
                "deferrable", "initially", "storage", "compression"}
OFF = {"false", "off", "0", "no"}
PSQL_VARIABLE = re.compile(r""":(?:[A-Za-z_][A-Za-z0-9_]*|"[^"\n]*"|'[^'\n]*')""")
PERCENT_VARIABLE = re.compile(r"%\([A-Za-z_][A-Za-z0-9_.]*\)s")
UNREAD = "a table whose name could not be read"
ACTION_WORDS = {"add", "alter", "drop", "rename", "validate"}
BOUNDED_TYPES = {"varchar", "numeric", "decimal"}


class InputError(Exception):
    pass


def read_text(path):
    try:
        if path == "-":
            return sys.stdin.read()
        with open(path, "r", encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError) as error:
        raise InputError(f"cannot read {path}: {error}")


# ------------------------------------------------------------------ lexer

def read_quoted(text, start, quote, backslash):
    """Read a quoted token whose opening quote is at `start`. Return (content, next index)."""
    index, parts, size = start + 1, [], len(text)
    while index < size:
        char = text[index]
        if backslash and char == "\\" and index + 1 < size:
            parts.append(text[index:index + 2])
            index += 2
        elif char == quote:
            if index + 1 < size and text[index + 1] == quote:
                parts.append(quote)
                index += 2
            else:
                return "".join(parts), index + 1
        else:
            parts.append(char)
            index += 1
    return "".join(parts), size


def is_copy_from_stdin(statement):
    words = [value for kind, value, _, _ in statement if kind == "w"]
    return bool(words) and words[0] == "copy" and any(
        first == "from" and second == "stdin" for first, second in zip(words, words[1:]))


def split_statements(text):
    """Return a list of statements; each is a list of (kind, value, line, depth) tokens.

    Kinds: w word (lower-cased), q quoted identifier, s string, n number, p punctuation.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("﻿"):
        text = text[1:]
    statements, current = [], []
    index, line, depth, size = 0, 1, 0, len(text)
    atomic = 0  # nesting inside a BEGIN ATOMIC function body; its semicolons do not end the statement
    glue = (-1, False)  # (end index of the last identifier token, whether it holds a placeholder)

    def identifier(kind, value, start, end):
        """Add a word or a placeholder; a placeholder glued to a name (`{{prefix}}jobs`) is one name."""
        nonlocal glue
        placeholder = kind == "q"
        if current and glue[0] == start and (placeholder or glue[1]) and current[-1][0] in ("w", "q"):
            current[-1] = ("q", current[-1][1] + value, current[-1][2], current[-1][3])
            glue = (end, True)
        else:
            current.append((kind, value, line, depth))
            glue = (end, placeholder)

    def placeholder_end():
        """End index of a template or psql placeholder starting at `index`, or 0."""
        stop = text.find("\n", index)
        stop = size if stop == -1 else stop
        for opener, closer in (("{{", "}}"), ("${", "}"), ("<%=", "%>")):
            if text.startswith(opener, index):
                close = text.find(closer, index + len(opener), stop)
                return 0 if close == -1 else close + len(closer)
        if char == "%":
            match = PERCENT_VARIABLE.match(text, index)
            return match.end() if match else 0
        if char == ":" and not text.startswith("::", index):
            match = PSQL_VARIABLE.match(text, index)
            return match.end() if match else 0
        return 0

    def flush():
        nonlocal current, depth, atomic
        if current:
            statements.append(current)
        current, depth, atomic = [], 0, 0

    while index < size:
        char = text[index]
        if char == "\n":
            line += 1
            index += 1
        elif char in " \t\f\v":
            index += 1
        elif text.startswith("--", index):
            end = text.find("\n", index)
            index = size if end == -1 else end
        elif text.startswith("/*", index):
            level, index = 1, index + 2
            while index < size and level:
                if text.startswith("/*", index):
                    level, index = level + 1, index + 2
                elif text.startswith("*/", index):
                    level, index = level - 1, index + 2
                else:
                    line += text[index] == "\n"
                    index += 1
        elif char == "\\":
            # psql meta-command: runs to the end of the line; \g and friends send the statement.
            end = text.find("\n", index)
            end = size if end == -1 else end
            if re.match(r"\\(?:g|gx|gexec|gset|gdesc|watch|crosstabview)\b", text[index:end]):
                flush()
            index = end
        elif char in "{$<%:" and placeholder_end():
            end = placeholder_end()
            identifier("q", text[index:end], index, end)
            index = end
        elif text.startswith("{%", index) and text.find("%}", index) != -1:
            end = text.find("%}", index) + 2  # a template control block: no SQL of its own
            line += text.count("\n", index, end)
            index = end
        elif char == "'" or char == '"':
            content, end = read_quoted(text, index, char, False)
            current.append(("s" if char == "'" else "q", content, line, depth))
            line += text.count("\n", index, end)
            index = end
        elif char == "$":
            tag = DOLLAR_TAG.match(text, index)
            if tag:
                close = text.find(tag.group(0), tag.end())
                end = size if close == -1 else close + len(tag.group(0))
                current.append(("s", text[tag.end():size if close == -1 else close], line, depth))
                line += text.count("\n", index, end)
                index = end
            else:
                current.append(("p", "$", line, depth))
                index += 1
        elif WORD.match(text, index):
            end = WORD.match(text, index).end()
            word = text[index:end].lower()
            following = text[end:end + 1]
            if following == "'" and word in ("e", "b", "x", "n"):
                content, stop = read_quoted(text, end, "'", word == "e")
                current.append(("s", content, line, depth))
                line += text.count("\n", index, stop)
                index = stop
                continue
            if word == "u" and text[end:end + 2] in ("&'", '&"'):
                index = end + 1  # the quote is read on the next pass
                continue
            identifier("w", word, index, end)
            index = end
            if atomic:
                atomic += (word == "case") - (word == "end")
            elif (word == "atomic" and len(current) > 1 and current[-2][:2] == ("w", "begin")
                  and current[0][:2] == ("w", "create")):
                atomic = 1
        elif NUMBER.match(text, index):
            end = NUMBER.match(text, index).end()
            current.append(("n", text[index:end], line, depth))
            index = end
        elif char == ";":
            index += 1
            if depth or atomic:
                continue
            copy = is_copy_from_stdin(current)
            flush()
            if copy:  # inline COPY data runs up to a line holding only \.
                end = text.find("\n", index)
                index = size if end == -1 else end + 1
                line += end != -1
                while index < size:
                    end = text.find("\n", index)
                    end = size if end == -1 else end
                    row = text[index:end]
                    index = min(size, end + 1)
                    line += end < size
                    if row.strip() == "\\.":
                        break
        else:
            if text.startswith("::", index):
                current.append(("p", "::", line, depth))
                index += 2
                continue
            if char == ")":
                depth = max(0, depth - 1)
            current.append(("p", char, line, depth))
            if char == "(":
                depth += 1
            index += 1
    flush()
    return statements


# ----------------------------------------------------------------- helpers

class Cursor:
    def __init__(self, tokens, position=0):
        self.tokens, self.position = tokens, position

    def peek(self, offset=0):
        index = self.position + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def at_words(self, *words):
        for offset, word in enumerate(words):
            token = self.peek(offset)
            if token is None or token[0] != "w" or token[1] != word:
                return False
        return True

    def take(self, *words):
        if self.at_words(*words):
            self.position += len(words)
            return True
        return False

    def at_punct(self, value):
        token = self.peek()
        return token is not None and token[0] == "p" and token[1] == value

    def name(self):
        """Read ident[.ident...] and return it normalised, or None."""
        parts = []
        while True:
            token = self.peek()
            if token is None or token[0] not in ("w", "q"):
                break
            parts.append(token[1])
            self.position += 1
            if not self.at_punct("."):
                break
            self.position += 1
        return ".".join(parts) if parts else None

    def rest(self):
        return self.tokens[self.position:]


def known(name, names):
    """True when `name` matches a recorded name; a schema-less name matches on its last part."""
    if name is None:
        return False
    if name in names:
        return True
    last = name.rsplit(".", 1)[-1]
    return any(("." not in name or "." not in other) and other.rsplit(".", 1)[-1] == last for other in names)


def has_words(tokens, *words, depth=0):
    """True when the words appear consecutively at the given parenthesis depth."""
    flat = [token for token in tokens if token[3] == depth]
    for start in range(len(flat) - len(words) + 1):
        if all(flat[start + offset][:2] == ("w", word) for offset, word in enumerate(words)):
            return True
    return False


def paren_options(cursor):
    """Read `( name [value], ... )` at the cursor. Return {name: enabled}."""
    options = {}
    if not cursor.at_punct("("):
        return options
    cursor.position += 1
    expect_name = True
    while cursor.peek() is not None and not cursor.at_punct(")"):
        kind, value, _, _ = cursor.peek()
        if kind == "p" and value == ",":
            expect_name = True
        elif expect_name and kind == "w":
            following = cursor.peek(1)
            enabled = not (following is not None and following[0] in ("w", "n", "s")
                           and str(following[1]).lower() in OFF)
            options[value] = enabled
            expect_name = False
        cursor.position += 1
    cursor.position += 1
    return options


def split_actions(tokens):
    actions, current = [], []
    for token in tokens:
        if token[:2] == ("p", ",") and token[3] == 0:
            if current:
                actions.append(current)
            current = []
        else:
            current.append(token)
    if current:
        actions.append(current)
    return actions


def default_calls(tokens):
    """Classify the function calls in a column DEFAULT. Return (volatile names, unknown names)."""
    start = next((i for i, token in enumerate(tokens) if token[:2] == ("w", "default") and token[3] == 0
                  and (i == 0 or tokens[i - 1][:2] != ("w", "by"))), None)
    if start is None:
        return None
    expression = []
    for token in tokens[start + 1:]:
        if token[0] == "w" and token[3] == 0 and token[1] in DEFAULT_STOP:
            break
        expression.append(token)
    volatile, unknown = [], []
    for position, token in enumerate(expression):
        following = expression[position + 1] if position + 1 < len(expression) else None
        previous = expression[position - 1] if position else None
        if token[0] not in ("w", "q") or following is None or following[:2] != ("p", "("):
            continue
        if previous is not None and (previous[:2] == ("p", "::") or previous[:2] == ("w", "as")):
            continue  # a type with a modifier, as in ::numeric(10, 2)
        name = token[1].lower()
        if name in VOLATILE:
            volatile.append(name)
        elif name not in NOT_VOLATILE:
            unknown.append(name)
    return volatile, unknown


def column_label(table, column):
    column = column if column is not None else "(a column whose name could not be read)"
    return f"{column} on {UNREAD}" if table == UNREAD else f"{table}.{column}"


def finding(check, severity, line, message, fix):
    return {"id": check, "severity": severity, "where": f"line {line}", "message": message, "fix": fix, "_line": line}


# ------------------------------------------------------------------- lint

class Linter:
    def __init__(self, assume_transaction=False, state=None):
        state = state if state is not None else {}
        self.results = []
        # created in this file, or in an earlier file of the same call
        self.tables, self.indexes = state.setdefault("tables", set()), state.setdefault("indexes", set())
        self.in_transaction = assume_transaction
        self.assumed = assume_transaction  # no BEGIN or COMMIT seen yet; the tool's own transaction is open
        self.timeout, self.timeout_local = False, False
        self.lock_reported = False
        self.pending = set()      # (table, constraint) added NOT VALID in the open transaction
        self.proofs = state.setdefault("proofs", {})  # (table, constraint) -> [column, validated]

    def report(self, *arguments):
        self.results.append(finding(*arguments))

    def strong_lock(self, line, what):
        if self.timeout or self.lock_reported:
            return
        self.lock_reported = True
        self.report(
            "OPS-MIG-012", "medium", line,
            f"no lock_timeout is set before {what}, so it can wait for its table lock without limit",
            "Start the migration with SET lock_timeout to a bound you choose (for example '5s') and retry on timeout; "
            "the default of 0 waits forever.")

    def no_transaction(self, line, what):
        if self.in_transaction:
            where = ("the transaction the migration tool wraps around the file (--assume-transaction)"
                     if self.assumed else "a transaction block")
            self.report(
                "OPS-MIG-002", "high", line, f"{what} cannot run inside {where}, so the migration fails",
                "Move it out of BEGIN ... COMMIT into its own migration, with the migration tool's transaction "
                "wrapper turned off for that file.")

    def end_transaction(self):
        self.in_transaction = self.assumed = False
        self.pending.clear()
        if self.timeout_local:
            self.timeout, self.timeout_local = False, False

    # -- settings

    def set_timeout(self, value, local):
        enabled = not (value is None or value[:2] == ("w", "default") or ZERO.match(str(value[1])))
        self.timeout = enabled
        self.timeout_local = enabled and local and self.in_transaction

    def settings(self, statement):
        cursor = Cursor(statement)
        if cursor.take("set"):
            local = cursor.take("local")
            if not local:
                cursor.take("session")
            if cursor.take("lock_timeout"):
                if cursor.at_punct("=") or cursor.at_words("to"):
                    cursor.position += 1
                self.set_timeout(cursor.peek(), local)
        elif cursor.take("reset") and (cursor.at_words("lock_timeout") or cursor.at_words("all")):
            self.timeout = self.timeout_local = False
        for position, token in enumerate(statement):
            if token[:2] == ("w", "set_config") and position + 4 < len(statement):
                name, value = statement[position + 2], statement[position + 4]
                if name[0] == "s" and name[1].lower() == "lock_timeout":
                    local = statement[position + 6][1] in ("true", "t", "on") if position + 6 < len(statement) else False
                    self.set_timeout(value, local)

    # -- statements

    def statement(self, statement):
        line = statement[0][2]
        cursor = Cursor(statement)
        self.settings(statement)
        if cursor.at_words("begin") or cursor.at_words("start", "transaction"):
            self.in_transaction, self.assumed = True, False
            self.pending.clear()
        elif cursor.at_words("commit") or cursor.at_words("end") or cursor.at_words("abort") or cursor.at_words("rollback"):
            if has_words(statement, "prepared") or (statement[0][1] == "rollback" and has_words(statement, "to")):
                return
            self.end_transaction()
            if has_words(statement, "and", "chain"):
                self.in_transaction = True
        elif cursor.at_words("prepare", "transaction"):
            self.end_transaction()
        elif cursor.take("create"):
            self.create(cursor, line)
        elif cursor.take("alter", "table"):
            self.alter_table(cursor, line)
        elif cursor.take("drop", "table"):
            self.drop_table(cursor, line)
        elif cursor.take("drop", "index"):
            self.drop_index(cursor, line)
        elif cursor.take("truncate"):
            self.truncate(cursor, line)
        elif cursor.take("vacuum"):
            self.vacuum(cursor, line)
        elif cursor.take("cluster") or cursor.take("repack"):
            self.rewrite(cursor, line, statement[0][1])
        elif cursor.take("reindex"):
            self.reindex(cursor, line)
        elif cursor.at_words("update") or cursor.at_words("delete") or cursor.at_words("with"):
            self.write(statement)
        if not self.in_transaction:
            self.pending.clear()

    def create(self, cursor, line):
        while cursor.peek() is not None and cursor.peek()[:2] in (
                ("w", "global"), ("w", "local"), ("w", "temp"), ("w", "temporary"), ("w", "unlogged")):
            cursor.position += 1
        if cursor.take("table") or cursor.take("materialized", "view") or cursor.take("foreign", "table"):
            cursor.take("if", "not", "exists")
            name = cursor.name()
            if name:
                self.tables.add(name)
            return
        cursor.take("unique")
        if not cursor.take("index"):
            return
        concurrently = cursor.take("concurrently")
        cursor.take("if", "not", "exists")
        index = None if cursor.at_words("on") else cursor.name()
        if not cursor.take("on"):
            return
        only = cursor.take("only")
        table = cursor.name() or UNREAD
        if index:
            self.indexes.add(index)
        if concurrently:
            self.no_transaction(line, "CREATE INDEX CONCURRENTLY")
        elif not only and not known(table, self.tables):
            self.strong_lock(line, f"CREATE INDEX on {table} (line {line})")
            self.report(
                "OPS-MIG-001", "high", line,
                f"CREATE INDEX on {table} without CONCURRENTLY blocks inserts, updates and deletes for the whole build",
                "Use CREATE INDEX CONCURRENTLY outside a transaction block; if it fails, drop the invalid index it "
                "leaves and retry. On a partitioned table, build each partition concurrently and create the parent "
                "index with ON ONLY.")

    def alter_table(self, cursor, line):
        cursor.take("if", "exists")
        cursor.take("only")
        if cursor.at_words("all", "in"):
            return
        table = cursor.name()
        if table is None:
            table = UNREAD  # skip what could not be read and still check the actions that follow
            while cursor.peek() is not None and not (
                    cursor.peek()[0] == "w" and cursor.peek()[3] == 0 and cursor.peek()[1] in ACTION_WORDS):
                cursor.position += 1
        if cursor.at_punct("*"):
            cursor.position += 1
        actions = split_actions(cursor.rest())
        if not actions:
            return
        if known(table, self.tables):
            for action in actions:
                step = Cursor(action)
                renamed = step.name() if step.take("rename", "to") else None
                if renamed:
                    self.tables.add(renamed)
            return
        if any(action[0][:2] != ("w", "validate") for action in actions):
            self.strong_lock(line, f"ALTER TABLE {table} (line {line})")
        for action in actions:
            self.action(table, action)

    def action(self, table, action):
        line = action[0][2]
        step = Cursor(action)
        if step.take("add"):
            constraint = (step.at_words("constraint") or step.at_words("check") or step.at_words("unique")
                          or step.at_words("primary", "key") or step.at_words("foreign", "key")
                          or step.at_words("exclude") or step.at_words("not", "null"))
            if constraint:
                self.add_constraint(table, action, step, line)
            else:
                step.take("column")
                self.add_column(table, action, step, line)
        elif step.take("validate", "constraint"):
            name = step.name()
            if (table, name) in self.pending:
                self.report(
                    "OPS-MIG-007", "medium", line,
                    f"VALIDATE CONSTRAINT {name} runs in the same transaction as its NOT VALID add, so the lock taken "
                    "by the add is held for the whole validation scan",
                    "Commit after the NOT VALID add and run VALIDATE CONSTRAINT in a separate transaction or migration.")
            if (table, name) in self.proofs:
                self.proofs[(table, name)][1] = True
        elif step.take("alter"):
            step.take("column")
            column = step.name()
            if step.take("set", "not", "null"):
                if not any(key[0] == table and proof == [column, True] for key, proof in self.proofs.items()):
                    self.not_null(table, column, line)
            elif step.take("type") or step.take("set", "data", "type"):
                self.column_type(table, column, step.rest(), line)
        elif step.take("drop") and not step.at_words("constraint"):
            step.take("column")
            step.take("if", "exists")
            column = step.name()
            if column is None:
                return
            self.report(
                "OPS-MIG-010", "medium", line,
                f"DROP COLUMN {column_label(table, column)} breaks every running application version that still reads or writes it",
                "Ship code that no longer references the column first, then drop it in a later migration.")
        elif step.take("rename") and not step.at_words("constraint"):
            if step.take("to"):
                name = step.name()
                what = f"table {table} to {name}"
            else:
                step.take("column")
                name = step.name()
                what = f"column {column_label(table, name)}"
            if name is None:
                return
            self.report(
                "OPS-MIG-011", "medium", line,
                f"RENAME of {what} breaks every running application version that uses the old name",
                "Add the new name next to the old one (a new column with dual writes, or a view), move the "
                "application, then remove the old name in a later migration.")

    def not_null(self, table, column, line):
        self.report(
            "OPS-MIG-005", "high", line,
            f"NOT NULL on {column_label(table, column)} scans the whole table while holding ACCESS EXCLUSIVE",
            f"PostgreSQL 12+: add CHECK ({column or 'the column'} IS NOT NULL) NOT VALID, VALIDATE it in a later transaction, then "
            "SET NOT NULL skips the scan and the check can be dropped. PostgreSQL 18+: add the NOT NULL constraint "
            "NOT VALID and validate it.")

    def add_column(self, table, action, step, line):
        step.take("if", "not", "exists")
        column = column_label(table, step.name())
        rest = step.rest()
        reasons = []
        if rest and rest[0][0] == "w" and rest[0][1] in SERIAL_TYPES:
            reasons.append(f"type {rest[0][1]} (a nextval default)")
        if has_words(rest, "generated") and has_words(rest, "identity"):
            reasons.append("an identity")
        elif has_words(rest, "generated") and has_words(rest, "stored"):
            reasons.append("a stored generated expression")
        filled = bool(reasons)  # the column gets its values from a sequence or an expression
        calls = default_calls(rest)
        if calls and calls[0]:
            reasons.append(f"a volatile DEFAULT ({calls[0][0]}())")
        fix = ("Add the column plain and nullable (a constant DEFAULT is metadata-only since PostgreSQL 11), backfill "
               "in batches, then set the default or constraint.")
        if reasons:
            self.report(
                "OPS-MIG-003", "high", line,
                f"ADD COLUMN {column} with {reasons[0]} rewrites the whole table and its indexes under "
                "ACCESS EXCLUSIVE", fix)
        elif calls and calls[1]:
            self.report(
                "OPS-MIG-003", "low", line,
                f"ADD COLUMN {column} has a DEFAULT calling {calls[1][0]}(); if that function is volatile "
                "the whole table is rewritten",
                "Check the function's volatility (pg_proc.provolatile); if it is volatile, add the column without "
                "the default and backfill in batches.")
        if has_words(rest, "not", "null") and calls is None and not filled:
            self.report(
                "OPS-MIG-004", "medium", line,
                f"ADD COLUMN {column} NOT NULL without a DEFAULT fails on a table that already has rows",
                "Give it a constant DEFAULT (no rewrite since PostgreSQL 11), or add it nullable, backfill in batches "
                "and add NOT NULL afterwards.")

    def add_constraint(self, table, action, step, line):
        name = step.name() if step.take("constraint") else None
        not_valid = has_words(action, "not", "valid")
        skipped = not_valid or has_words(action, "not", "enforced")
        if not_valid:
            self.pending.add((table, name))
        if step.take("check"):
            body = step.rest()
            if (len(body) >= 6 and body[0][:2] == ("p", "(") and body[1][0] in ("w", "q")
                    and [token[1] for token in body[2:6]] == ["is", "not", "null", ")"]):
                self.proofs[(table, name)] = [body[1][1], not not_valid]
            if not skipped:
                self.report(
                    "OPS-MIG-006", "high", line,
                    f"ADD CHECK on {table} without NOT VALID scans the whole table while holding ACCESS EXCLUSIVE",
                    "Add it NOT VALID, commit, then run ALTER TABLE ... VALIDATE CONSTRAINT in a separate transaction; "
                    "validation takes only SHARE UPDATE EXCLUSIVE.")
        elif step.take("foreign", "key"):
            if not skipped:
                self.report(
                    "OPS-MIG-006", "high", line,
                    f"ADD FOREIGN KEY on {table} without NOT VALID checks every existing row while writes to both "
                    "tables are blocked (SHARE ROW EXCLUSIVE)",
                    "Add it NOT VALID, commit, then run ALTER TABLE ... VALIDATE CONSTRAINT in a separate transaction; "
                    "validation takes only SHARE UPDATE EXCLUSIVE.")
        elif step.take("not", "null"):
            if not skipped:
                self.not_null(table, step.name(), line)
        elif step.take("unique") or step.take("primary", "key"):
            kind = "UNIQUE" if action[step.position - 1][1] == "unique" else "PRIMARY KEY"
            if step.take("using", "index") and not step.at_words("tablespace"):
                return
            self.report(
                "OPS-MIG-008", "high", line,
                f"ADD {kind} on {table} builds its index while holding ACCESS EXCLUSIVE, blocking reads and writes",
                f"CREATE UNIQUE INDEX CONCURRENTLY first, then ADD CONSTRAINT ... {kind} USING INDEX <index>. For a "
                "primary key make the columns NOT NULL beforehand, or the command scans the table.")

    def column_type(self, table, column, rest, line):
        target = []
        for token in rest:
            if token[0] == "w" and token[3] == 0 and token[1] in ("using", "collate"):
                break
            target.append(token[1])
        converted = has_words(rest, "using") or has_words(rest, "collate")
        column = column_label(table, column)
        bounded = "(" in target and (target[0] in BOUNDED_TYPES or target[:2] == ["character", "varying"])
        if not converted and bounded:
            kind = "numeric" if target[0] in ("numeric", "decimal") else "varchar"
            self.report(
                "OPS-MIG-009", "medium", line,
                f"ALTER COLUMN {column} TYPE {kind}(...) rewrites the table unless it only "
                + ("raises the precision of a numeric column" if kind == "numeric"
                   else "raises the length limit of a varchar column")
                + " (no rewrite since PostgreSQL 9.2); the script cannot see the old type",
                "Confirm the current column type. A wider limit on the same type is safe; a narrower one or a "
                "different old type needs a new column and a batched backfill.")
        elif not converted and target in (["text"], ["varchar"], ["character", "varying"]):
            self.report(
                "OPS-MIG-009", "medium", line,
                f"ALTER COLUMN {column} TYPE {' '.join(target)} avoids a rewrite only when the old type is "
                "binary coercible to it (for example varchar); any other old type rewrites the table",
                "Confirm the current column type; if it is not varchar or text, use a new column and a batched backfill.")
        else:
            self.report(
                "OPS-MIG-009", "high", line,
                f"ALTER COLUMN {column} TYPE normally rewrites the whole table and its indexes under "
                "ACCESS EXCLUSIVE",
                "Add a new column of the new type, write to both, backfill in batches, switch readers, then drop the "
                "old column. Only binary-coercible changes with an unchanged USING skip the rewrite.")

    def name_list(self, cursor):
        names = []
        while cursor.peek() is not None:
            cursor.take("only")
            name = cursor.name()
            if name is None:
                break
            names.append(name)
            if cursor.at_punct("*"):
                cursor.position += 1
            if not cursor.at_punct(","):
                break
            cursor.position += 1
        return names

    def drop_table(self, cursor, line):
        cursor.take("if", "exists")
        names = [name for name in self.name_list(cursor) if name not in ("cascade", "restrict")]
        old = [name for name in names if not known(name, self.tables)]
        if old:
            self.strong_lock(line, f"DROP TABLE {old[0]} (line {line})")
            self.report(
                "OPS-MIG-010", "medium", line,
                f"DROP TABLE {', '.join(old)} breaks every running application version that still uses it",
                "Ship code that no longer references the table first, then drop it in a later migration.")

    def drop_index(self, cursor, line):
        concurrently = cursor.take("concurrently")
        cursor.take("if", "exists")
        names = [name for name in self.name_list(cursor) if name not in ("cascade", "restrict")]
        if concurrently:
            self.no_transaction(line, "DROP INDEX CONCURRENTLY")
        elif any(not known(name, self.indexes) for name in names):
            self.strong_lock(line, f"DROP INDEX (line {line})")
            self.report(
                "OPS-MIG-017", "low", line,
                "DROP INDEX without CONCURRENTLY takes ACCESS EXCLUSIVE on the index's table until the drop completes",
                "Use DROP INDEX CONCURRENTLY outside a transaction block: one index per statement, no CASCADE, and "
                "not for an index that backs a constraint.")

    def truncate(self, cursor, line):
        cursor.take("table")
        old = [name for name in self.name_list(cursor) if not known(name, self.tables)]
        if old:
            self.strong_lock(line, f"TRUNCATE {old[0]} (line {line})")
            self.report(
                "OPS-MIG-016", "medium", line,
                f"TRUNCATE {', '.join(old)} removes every row under ACCESS EXCLUSIVE and is not MVCC-safe",
                "Confirm with the owner that the data may go and nothing reads the table during the deploy; use "
                "batched DELETE when concurrent access has to continue.")

    def vacuum(self, cursor, line):
        self.no_transaction(line, "VACUUM")
        options = paren_options(cursor)
        while cursor.peek() is not None and cursor.peek()[0] == "w" and cursor.peek()[1] in (
                "full", "freeze", "verbose", "analyze", "analyse"):
            options[cursor.peek()[1]] = True
            cursor.position += 1
        if options.get("full"):
            self.rewrite(cursor, line, "vacuum full", parsed=True)

    def rewrite(self, cursor, line, command, parsed=False):
        options = {} if parsed else paren_options(cursor)
        cursor.take("verbose")
        table = cursor.name()
        if known(table, self.tables) or (command == "repack" and options.get("concurrently")):
            return
        self.report(
            "OPS-MIG-014", "high", line,
            f"{command.upper()} rewrites the table under ACCESS EXCLUSIVE, blocking reads and writes until it finishes",
            "Plain VACUUM is usually enough. On PostgreSQL 19+ use REPACK (CONCURRENTLY); on older versions run it "
            "in an agreed maintenance window.")

    def reindex(self, cursor, line):
        options = paren_options(cursor)
        target = cursor.peek()[1] if cursor.peek() is not None else ""
        cursor.position += 1
        concurrently = cursor.take("concurrently") or options.get("concurrently")
        if concurrently:
            self.no_transaction(line, "REINDEX CONCURRENTLY")
        elif target != "system" and not (target == "table" and known(cursor.name(), self.tables)):
            self.report(
                "OPS-MIG-015", "medium", line,
                "REINDEX without CONCURRENTLY blocks writes to the table and any query that would use the index",
                "Use REINDEX ... CONCURRENTLY (PostgreSQL 12+) outside a transaction block.")

    def write(self, statement):
        """UPDATE or DELETE without WHERE, as a statement or as a data-modifying CTE."""
        for start, token in enumerate(statement):
            if token[0] != "w" or token[1] not in ("update", "delete"):
                continue
            depth = token[3]
            previous = statement[start - 1] if start else None
            if depth == 0:
                first = next((item for item in statement if item[3] == 0 and item[0] == "w" and item[1] in (
                    "update", "delete", "insert", "select", "merge", "values")), None)
                if first is not token:
                    continue
            elif previous is None or previous[:2] != ("p", "(") or start < 2 or statement[start - 2][0] != "w" \
                    or statement[start - 2][1] not in ("as", "materialized"):
                continue
            body = [token]
            for item in statement[start + 1:]:
                if item[3] < depth:
                    break
                body.append(item)
            cursor = Cursor(body, 1)
            if token[1] == "delete" and not cursor.take("from"):
                continue
            cursor.take("only")
            table = cursor.name()
            if table is None and cursor.peek() is None:
                continue  # a bare keyword, not a statement
            table = table or UNREAD
            if known(table, self.tables) or has_words(body, "where", depth=depth):
                continue
            self.report(
                "OPS-MIG-013", "medium", token[2],
                f"{token[1].upper()} on {table} without WHERE touches every row in one transaction and holds the "
                "row locks until it commits",
                "Run it in batches by key range, each batch in its own transaction, separate from the schema change.")


def lint(text, assume_transaction=False, state=None):
    """Lint one file. `state` carries created tables, indexes and validated checks from earlier files."""
    statements = split_statements(text)
    if not statements:
        raise InputError("no SQL statements found; the file is empty or only comments")
    linter = Linter(assume_transaction, state)
    for statement in statements:
        linter.statement(statement)
    results = linter.results
    results.sort(key=lambda item: (item["_line"], item["id"]))
    for item in results:
        del item["_line"]
    return results


def build_report(findings, fail_on, extra):
    counts = {name: 0 for name in reversed(SEVERITIES)}
    for item in findings:
        counts[item["severity"]] += 1
    failed = fail_on != "none" and any(
        SEVERITIES.index(item["severity"]) >= SEVERITIES.index(fail_on) for item in findings)
    report = {"tool": "migration_lint"}
    report.update(extra)
    report["summary"] = {"findings": len(findings), "by_severity": counts, "fail_on": fail_on, "failed": failed}
    report["findings"] = findings
    return report, failed


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lint PostgreSQL migration files. Reads the files only; connects to nothing.")
    parser.add_argument("migration", nargs="+",
                        help="path to a .sql migration (or - for stdin); give several in the order they run")
    parser.add_argument("--assume-transaction", action="store_true",
                        help="the migration tool wraps each file in a transaction, so OPS-MIG-002 applies "
                             "without a visible BEGIN")
    parser.add_argument("--fail-on", choices=["high", "medium", "low", "info", "none"], default="high",
                        help="lowest severity that makes the exit code 1 (default high)")
    args = parser.parse_args(argv)
    state, per_file, earlier = {}, [], []
    try:
        if args.migration.count("-") > 1:
            raise InputError("stdin (-) can be given only once")
        for path in args.migration:
            text = read_text(path)
            inherited = sorted(state.get("tables", ()))
            try:
                findings = lint(text, args.assume_transaction, state)
            except InputError as error:
                raise InputError(f"{path}: {error}" if len(args.migration) > 1 else str(error))
            per_file.append((path, findings))
            earlier = inherited or earlier
    except InputError as error:
        print(json.dumps({"tool": "migration_lint", "error": str(error)}, indent=2))
        return 2
    if len(per_file) == 1:
        report, failed = build_report(per_file[0][1], args.fail_on, {"file": per_file[0][0]})
    else:
        files = []
        for path, findings in per_file:
            one, _ = build_report(findings, args.fail_on, {"file": path})
            del one["tool"]
            files.append(one)
        notes = []
        if earlier:
            shown = ", ".join(earlier[:20]) + (" and more" if len(earlier) > 20 else "")
            notes.append("Tables created by an earlier file in this call are treated as new and empty in later "
                         f"files: {shown}")
        report, failed = build_report([item for _, findings in per_file for item in findings], args.fail_on, {})
        del report["findings"]
        report["summary"] = {"files": len(files), **report["summary"]}
        report = {"tool": "migration_lint", "files": files, "notes": notes, "summary": report["summary"]}
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
