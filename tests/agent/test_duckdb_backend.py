"""The DuckDB backend (Phase 4 step 2) must give the same answers as Databricks.

Gold is built from the fake workbook with the real Spark code, saved as Parquet, and every query the agent is
measured on (the 55 golden reference queries) plus the semantic layer's examples runs twice: on Spark SQL
(standing in for Databricks) and on DuckDB through the backend. The results must match.
"""

import math
from pathlib import Path

import pyarrow.parquet as pq
import pytest
import yaml

from analyst_agent.agent import duckdb_backend, tools
from analyst_agent.demo.fake_sheet import make_workbook
from analyst_agent.transform.gold import daily_living_spend, dim_date, fact_transaction, monthly_summary
from analyst_agent.transform.silver_transactions import build_silver

ROOT = Path(__file__).resolve().parents[2]
BRONZE = ("snapshot_file string, snapshot_ts string, tab string, tab_index int, row_num int, "
          "raw array<string>, formatted array<string>, formula array<string>")


def reference_queries() -> list[tuple[str, str]]:
    golden = yaml.safe_load((ROOT / "evals" / "golden.yml").read_text(encoding="utf-8"))["questions"]
    examples = tools.load_dataset("money")["examples"]
    return ([(q["id"], q["sql"]) for q in golden if q.get("sql")]
            + [(f"example {i + 1}", e["sql"]) for i, e in enumerate(examples)])


@pytest.fixture(scope="module")
def gold(spark, tmp_path_factory):
    """Gold from the fake workbook: registered in Spark, and written as Parquet for DuckDB."""
    import sys
    sys.path.insert(0, str(ROOT / "tests" / "demo"))
    from test_fake_sheet import bronze_rows

    silver = build_silver(spark.createDataFrame(bronze_rows(make_workbook(seed=7)), BRONZE), row_rules=False)
    fact, dates = fact_transaction(silver), dim_date(silver)
    tables = {"fact_transaction": fact, "dim_date": dates,
              "daily_living_spend": daily_living_spend(fact, dates), "monthly_summary": monthly_summary(fact, dates)}
    folder = tmp_path_factory.mktemp("demo_gold")
    for name, df in tables.items():
        table = df.toArrow()                     # computed once; otherwise every query reruns the pipeline
        pq.write_table(table, folder / f"{name}.parquet")
        spark.createDataFrame(table).createOrReplaceTempView(name)
    return folder


def normalise(value):
    """Compare values, not formats: numbers to 6 significant digits, lists as sorted sets."""
    if value is None:
        return None
    if isinstance(value, str) and value.startswith("["):
        import json
        return tuple(sorted(normalise(v) for v in json.loads(value)))
    if isinstance(value, (list, tuple)):
        return tuple(sorted(str(normalise(v)) for v in value))
    try:
        number = float(value)
        return float(f"{number:.6g}") if math.isfinite(number) else value
    except (TypeError, ValueError):
        return str(value).lower() if str(value).lower() in ("true", "false") else str(value)


def as_rows(rows, ordered: bool):
    out = [tuple(normalise(v) for v in r) for r in rows]
    return out if ordered else sorted(out, key=repr)


@pytest.mark.parametrize("qid, sql", reference_queries(), ids=[q for q, _ in reference_queries()])
def test_duckdb_matches_spark(spark, gold, qid, sql):
    dataset = tools.load_dataset("money")
    safe = tools.check_sql(sql, dataset)
    expected = [[duckdb_backend.as_text(v) for v in r] for r in spark.sql(safe).collect()]
    got = duckdb_backend.run(safe, dataset, gold)
    assert "error" not in got, f"{qid}: {got.get('error')}\n{duckdb_backend.to_duckdb(safe)}"
    ordered = "order by" in safe.lower()
    assert as_rows(got["rows"], ordered) == as_rows(expected, ordered), qid


def test_no_file_access_from_a_query(gold):
    # Even if a query slipped past check_sql, DuckDB itself refuses to read files after loading.
    con = duckdb_backend.connect(str(gold), tuple(sorted(tools.load_dataset("money")["tables"])))
    with pytest.raises(Exception, match="(?i)external|access|disabled"):
        con.cursor().execute("SELECT * FROM read_csv('pyproject.toml')").fetchall()
    with pytest.raises(Exception, match="(?i)lock|configuration"):
        con.cursor().execute("SET enable_external_access = true")


def test_backend_switch(monkeypatch, gold):
    monkeypatch.setenv("ANALYST_BACKEND", "duckdb")
    monkeypatch.setenv("ANALYST_DUCKDB_DIR", str(gold))
    result = tools.run_sql("SELECT count(*) AS n FROM monthly_summary")
    assert result["columns"] == ["n"] and int(result["rows"][0][0]) > 0
    assert "LIMIT 200" in result["sql"]                                  # the same guardrails ran first
    assert "error" in tools.run_sql("DROP TABLE monthly_summary")       # and still reject what they did before
    monkeypatch.setenv("ANALYST_BACKEND", "postgres")
    with pytest.raises(ValueError):
        tools.backend()


def test_missing_data_is_a_clear_error(tmp_path):
    got = duckdb_backend.run("SELECT 1 FROM monthly_summary", tools.load_dataset("money"), tmp_path)
    assert "demo data isn't available" in got["error"]
