"""The SQL sandbox: each layer from DECISIONS.md D6, tested on a tiny throwaway database."""

import duckdb
import pytest

from taxi_sql_agent.sandbox import Sandbox, SqlRejected, SqlTimeout, check_statement, open_database


@pytest.fixture()
def sandbox(tmp_path):
    db_path = tmp_path / "t.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute("CREATE TABLE t AS SELECT range AS i FROM range(100)")
    con.close()
    (tmp_path / "secret.csv").write_text("a\n1\n")
    locked = open_database(db_path)
    yield Sandbox(locked)
    locked.close()


def test_select_returns_columns_and_rows(sandbox):
    result = sandbox.run("SELECT i, i * 2 AS twice FROM t WHERE i < 3 ORDER BY i")
    assert result.columns == ["i", "twice"]
    assert result.rows == [(0, 0), (1, 2), (2, 4)]
    assert result.truncated is False


def test_row_cap_sets_truncated(sandbox):
    over = sandbox.run("SELECT i FROM t", max_rows=50)
    assert len(over.rows) == 50 and over.truncated is True
    exact = sandbox.run("SELECT i FROM t LIMIT 50", max_rows=50)
    assert len(exact.rows) == 50 and exact.truncated is False


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "WITH a AS (SELECT 1 AS x) SELECT x FROM a",
        "DESCRIBE t",
        "FROM t LIMIT 1",
        "SELECT 1;",
    ],
)
def test_single_select_check_allows(sandbox, sql):
    check_statement(sandbox.cursor, sql)  # must not raise


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO t VALUES (1)",
        "CREATE TEMP TABLE x AS SELECT 1",  # succeeds on a read-only database without this check
        "DROP TABLE t",
        "PRAGMA version",
        "SET threads = 1",
        "ATTACH 'other.duckdb'",
        "COPY t TO 'out.csv'",
        "INSTALL httpfs",
        "EXPLAIN SELECT 1",
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE t",
        "",
        "-- only a comment",
    ],
)
def test_single_select_check_rejects(sandbox, sql):
    with pytest.raises(SqlRejected):
        sandbox.run(sql)


def test_read_only_blocks_writes_even_without_the_check(sandbox):
    with pytest.raises(duckdb.Error, match="read-only"):
        sandbox.cursor.execute("CREATE TABLE z (i INTEGER)")


def test_file_access_is_disabled(sandbox, tmp_path):
    path = str(tmp_path / "secret.csv").replace("'", "''")
    with pytest.raises(duckdb.PermissionException):
        sandbox.run(f"SELECT * FROM read_csv('{path}')")


def test_configuration_is_locked(sandbox):
    with pytest.raises(duckdb.Error, match="locked"):
        sandbox.cursor.execute("SET enable_external_access = true")


def test_timeout_interrupts_and_the_cursor_still_works(sandbox):
    with pytest.raises(SqlTimeout):
        sandbox.run("SELECT count(*) FROM range(10000000000) a, range(10) b", timeout_s=0.3)
    assert sandbox.run("SELECT 42").rows == [(42,)]
