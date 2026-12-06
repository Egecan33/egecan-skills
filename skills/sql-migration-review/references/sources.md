# Sources

The checks and their wording are this skill's own; nothing is copied from the pages below. Publisher of every page: PostgreSQL Global Development Group. "Current" was version 19 when checked.

- [ALTER TABLE](https://www.postgresql.org/docs/current/sql-altertable.html) — PostgreSQL 19 docs, 2026. Lock level per subform; which `ADD COLUMN` forms and type changes rewrite the table; the `SET NOT NULL` scan and the check that avoids it; `NOT VALID` and `VALIDATE CONSTRAINT`; foreign-key locks on both tables; `USING INDEX`. Basis for checks 003 and 005 to 009. Checked 2026-12-06.
- [ALTER TABLE, version 18](https://www.postgresql.org/docs/18/sql-altertable.html) — PostgreSQL 18 docs, 2025. `NOT VALID` also covers not-null constraints; the version 17 page, also opened, limits it to foreign keys and checks. Basis for the 18 note in check 005. Checked 2026-12-06.
- [ALTER TABLE, version 12](https://www.postgresql.org/docs/12/sql-altertable.html) — PostgreSQL 12 docs, 2019. First page saying a valid check lets `SET NOT NULL` skip its scan; the version 11 page, also opened, has no such shortcut. Checked 2026-12-06.
- [ALTER TABLE, version 10](https://www.postgresql.org/docs/10/sql-altertable.html) — PostgreSQL 10 docs, 2017. Any `ADD COLUMN` with a default rewrites the table, so the constant-default shortcut starts with 11. Checked 2026-12-06.
- [Release 11](https://www.postgresql.org/docs/11/release-11.html) — PostgreSQL 11 docs, 2018. A column with a non-null default no longer forces a rewrite. Checked 2026-12-06.
- [Release 12](https://www.postgresql.org/docs/12/release-12.html) — PostgreSQL 12 docs, 2019. Adds `REINDEX CONCURRENTLY` and the `SET NOT NULL` scan shortcut. Checked 2026-12-06.
- [Modifying Tables](https://www.postgresql.org/docs/current/ddl-alter.html) — PostgreSQL 19 docs, 2026. A new column is filled with its default, or null without one. Background for checks 003, 004, 010 and 011. Checked 2026-12-06.
- [CREATE INDEX](https://www.postgresql.org/docs/current/sql-createindex.html) — PostgreSQL 19 docs, 2026. A normal build blocks writes; `CONCURRENTLY` does not, cannot run in a transaction block, may leave an invalid index, and is unsupported on partitioned tables (`ON ONLY` instead). Basis for checks 001 and 002. Checked 2026-12-06.
- [DROP INDEX](https://www.postgresql.org/docs/current/sql-dropindex.html) — PostgreSQL 19 docs, 2026. A normal drop takes `ACCESS EXCLUSIVE` on the table; `CONCURRENTLY` takes one index, no `CASCADE`, and no transaction block. Basis for checks 002 and 017. Checked 2026-12-06.
- [REINDEX](https://www.postgresql.org/docs/current/sql-reindex.html) — PostgreSQL 19 docs, 2026. A plain rebuild locks out writes and readers of that index; `CONCURRENTLY` avoids this, cannot run in a transaction block and is unavailable for `SYSTEM`. Basis for checks 002 and 015. Checked 2026-12-06.
- [VACUUM](https://www.postgresql.org/docs/current/sql-vacuum.html) — PostgreSQL 19 docs, 2026. `FULL` writes a new copy of the table under an exclusive lock and is deprecated in favour of `REPACK`; `VACUUM` cannot run in a transaction block. Basis for checks 002 and 014. Checked 2026-12-06.
- [CLUSTER, version 18](https://www.postgresql.org/docs/18/sql-cluster.html) — PostgreSQL 18 docs, 2025. Takes `ACCESS EXCLUSIVE`, blocking reads and writes; the current page defines it as `REPACK ... USING INDEX`. Basis for check 014. Checked 2026-12-06.
- [REPACK](https://www.postgresql.org/docs/current/sql-repack.html) — PostgreSQL 19 docs, 2026. Rewrites a table under `ACCESS EXCLUSIVE` unless `CONCURRENTLY` is given; the concurrent form is not MVCC-safe. Basis for check 014. Checked 2026-12-06.
- [TRUNCATE](https://www.postgresql.org/docs/current/sql-truncate.html) — PostgreSQL 19 docs, 2026. Takes `ACCESS EXCLUSIVE` and is not MVCC-safe. Basis for check 016. Checked 2026-12-06.
- [Explicit Locking](https://www.postgresql.org/docs/current/explicit-locking.html) — PostgreSQL 19 docs, 2026. Lock modes and conflicts; locks last to the end of the transaction; `UPDATE` and `DELETE` take row locks; a lock wait has no limit. Basis for checks 007, 012 and 013. Checked 2026-12-06.
- [Client Connection Defaults](https://www.postgresql.org/docs/current/runtime-config-client.html) — PostgreSQL 19 docs, 2026. `lock_timeout` aborts a statement that waits too long for a lock; zero, the default, disables it. Basis for check 012. Checked 2026-12-06.
- [SET](https://www.postgresql.org/docs/current/sql-set.html) — PostgreSQL 19 docs, 2026. `SET LOCAL` lasts to the end of the transaction and does nothing outside one. Basis for how `lock_timeout` is scoped. Checked 2026-12-06.
- [DELETE](https://www.postgresql.org/docs/current/sql-delete.html) — PostgreSQL 19 docs, 2026. Without `WHERE` every row is deleted. Basis for check 013. Checked 2026-12-06.
- [Numeric Types](https://www.postgresql.org/docs/current/datatype-numeric.html) — PostgreSQL 19 docs, 2026. `serial` is shorthand for an integer column with a `nextval` default. Basis for check 003. Checked 2026-12-06.
- [Function Volatility Categories](https://www.postgresql.org/docs/current/xfunc-volatility.html) — PostgreSQL 19 docs, 2026. Names `random()`, `currval()` and `timeofday()` as volatile and the `current_timestamp` family as stable. Basis for the function lists in check 003. Checked 2026-12-06.
- [Lexical Structure](https://www.postgresql.org/docs/current/sql-syntax-lexical.html) — PostgreSQL 19 docs, 2026. Strings, quoted identifiers, dollar quoting, nesting comments. Basis for the lexer. Checked 2026-12-06.

## Rules of thumb, not sourced

- Checks 010 and 011: that a drop or rename breaks the running application version, and the code-first order, are deployment practice; the documentation only describes the commands.
- Check 012: the pages say a lock wait has no limit and what `lock_timeout` does; that other queries queue behind a waiting DDL statement, and which value to use, are not stated there.
- Check 004: the failure on a non-empty table is inferred from "a new column is filled with null"; the pages opened do not show the error.
- Check 003: the volatility of `nextval`, `gen_random_uuid` and most of the script's list comes from the catalog (`pg_proc.provolatile`), not from a page opened here. The not-volatile list is this skill's too.
- Check 013: batching a backfill is common practice; the documentation supports only that row locks last until the transaction ends.
- Whether a migration tool wraps a file in a transaction: no tool documentation was opened.
- Treating a table created in the same file as empty, and all severity levels, are this skill's judgement.
