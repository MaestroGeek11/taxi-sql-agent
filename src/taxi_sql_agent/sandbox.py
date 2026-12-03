"""Run model-written SQL safely (DECISIONS.md D6).

Five layers: the database file opens read-only; file and network access are switched off; the
configuration is locked so SQL can't switch them back on; DuckDB's own parser must see exactly
one SELECT; and every query has a time limit and a cap on the rows that come back.
"""

from __future__ import annotations

import datetime as dt
import math
import threading
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import duckdb

from . import config


class SqlRejected(Exception):
    """The statement check refused the SQL before it ran."""


class SqlTimeout(Exception):
    """The query ran past the time limit and was interrupted."""


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple]  # raw Python values from DuckDB (the eval compares these)
    truncated: bool  # True when the query had more rows than max_rows
    ms: float

    def json_rows(self) -> list[list]:
        return [[to_json_value(v) for v in row] for row in self.rows]


def open_database(db_path: Path = config.DB_PATH) -> duckdb.DuckDBPyConnection:
    """One locked-down connection per process; each run takes its own cursor from it."""
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found: run `uv run taxi-agent setup` first")
    return duckdb.connect(
        str(db_path),
        read_only=True,
        config={
            "enable_external_access": False,
            "memory_limit": config.DUCKDB_MEMORY_LIMIT,
            "lock_configuration": True,
        },
    )


def check_statement(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    """Allow exactly one statement, and only a SELECT, as DuckDB's parser sees it.

    Syntax errors are not caught here: they reach the model as ordinary SQL errors to fix.
    """
    statements = con.extract_statements(sql)
    if len(statements) != 1:
        raise SqlRejected(f"expected exactly one SQL statement, got {len(statements)}")
    kind = statements[0].type
    if kind != duckdb.StatementType.SELECT:
        raise SqlRejected(f"only SELECT statements are allowed, got {kind.name}")


class Sandbox:
    """Runs one query at a time on its own cursor. Not shared between threads."""

    def __init__(self, con: duckdb.DuckDBPyConnection):
        self.cursor = con.cursor()

    def run(
        self,
        sql: str,
        max_rows: int = config.MAX_ROWS_TO_MODEL,
        timeout_s: float = config.SQL_TIMEOUT_S,
    ) -> QueryResult:
        check_statement(self.cursor, sql)
        timer = threading.Timer(timeout_s, self.cursor.interrupt)
        started = time.perf_counter()
        timer.start()
        try:
            self.cursor.execute(sql)
            columns = [d[0] for d in self.cursor.description]
            fetched = self.cursor.fetchmany(max_rows + 1)
        except duckdb.InterruptException as exc:
            raise SqlTimeout(f"query stopped at the {timeout_s:g} s time limit") from exc
        finally:
            timer.cancel()
        ms = round((time.perf_counter() - started) * 1000, 1)
        return QueryResult(columns, fetched[:max_rows], len(fetched) > max_rows, ms)

    def close(self) -> None:
        self.cursor.close()


def to_json_value(value):
    """Turn a DuckDB value into something json.dumps can write, without losing meaning."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, (dt.timedelta, uuid.UUID)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [to_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): to_json_value(v) for k, v in value.items()}
    return str(value)
