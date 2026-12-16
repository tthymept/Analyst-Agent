"""Run the agent's SQL on DuckDB instead of Databricks (Phase 4 step 2), for the public website.

The agent still writes Databricks SQL, and `check_sql` still checks it first (one SELECT, the dataset's tables
only, a row limit). This module then translates the query to DuckDB's dialect with sqlglot and runs it on
in-memory copies of the gold tables, loaded from Parquet files:

  <folder>/fact_transaction.parquet   or   <folder>/fact_transaction/*.parquet   (one per table)

After loading, file access is switched off and the settings are locked, so a query can't read anything else
on the machine. Results come back in the same shape as the Databricks backend: every value as a string.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from decimal import Decimal
from functools import cache
from pathlib import Path

import sqlglot
from sqlglot import exp

DEFAULT_DIR = Path(__file__).resolve().parents[3] / "data" / "demo_gold"


def to_duckdb(safe_sql: str) -> str:
    """Databricks SQL (already through check_sql) -> DuckDB SQL. Table names lose their catalog and schema,
    which check_sql has already verified, because DuckDB holds the tables under their bare names."""
    tree = sqlglot.parse_one(safe_sql, read="databricks")
    for table in tree.find_all(exp.Table):
        table.set("catalog", None)
        table.set("db", None)
    return tree.sql(dialect="duckdb")


def _parquet_source(folder: Path, table: str) -> str:
    single, parts = folder / f"{table}.parquet", folder / table
    if single.is_file():
        path = single
    elif parts.is_dir():
        path = parts / "*.parquet"
    else:
        raise FileNotFoundError(f"No Parquet data for table '{table}' in {folder}")
    return "'" + path.as_posix().replace("'", "''") + "'"


@cache
def connect(folder: str, tables: tuple[str, ...]):
    """One in-memory database per folder: the tables copied in, then the door to the file system closed."""
    import duckdb
    con = duckdb.connect()
    for table in tables:
        con.execute(f'CREATE TABLE "{table}" AS SELECT * FROM read_parquet({_parquet_source(Path(folder), table)})')
    con.execute("SET enable_external_access = false")  # no more reading or writing files, no extensions
    con.execute("SET lock_configuration = true")       # and no query can switch it back on
    return con


def as_text(value) -> str | None:
    """The Databricks API returns every value as a string; do the same, so the agent sees one format."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return json.dumps([as_text(v) for v in value])
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def run(safe_sql: str, dataset: dict, folder: Path | str | None = None,
        max_rows: int = 200, timeout_s: float = 30) -> dict:
    """Run one query that has passed check_sql. Returns {columns, rows, truncated} or {error}."""
    import duckdb
    folder = str(folder or DEFAULT_DIR)
    try:
        cursor = connect(folder, tuple(sorted(dataset["tables"]))).cursor()
    except (FileNotFoundError, duckdb.Error) as e:
        return {"error": f"The demo data isn't available: {e}"}
    timer = threading.Timer(timeout_s, cursor.interrupt)  # DuckDB has no statement timeout of its own
    timer.start()
    try:
        cursor.execute(to_duckdb(safe_sql))
        rows = cursor.fetchmany(max_rows + 1)
        columns = [d[0] for d in cursor.description]
    except duckdb.Error as e:
        return {"error": str(e).splitlines()[0]}
    finally:
        timer.cancel()
        cursor.close()
    return {"columns": columns, "rows": [[as_text(v) for v in r] for r in rows[:max_rows]],
            "truncated": len(rows) > max_rows}
