"""The fake workbook (Phase 3 step 11a): it must look like the real sheet, be just as messy, and go through
the real silver and gold code with every data test passing.
"""

import json

import pytest

from analyst_agent.demo.fake_sheet import LAYOUTS, make_workbook
from analyst_agent.transform.gold import daily_living_spend, dim_date, fact_transaction, gold_tests, monthly_summary
from analyst_agent.transform.silver_transactions import balance_check, build_silver, data_tests

BRONZE = ("snapshot_file string, snapshot_ts string, tab string, tab_index int, row_num int, "
          "raw array<string>, formatted array<string>, formula array<string>")


def bronze_rows(book: dict) -> list[tuple]:
    """The workbook as bronze rows, the way databricks/notebooks/bronze/load_snapshots.py flattens a snapshot."""
    def cells(row):
        return [json.dumps(c, ensure_ascii=False) for c in row]

    out = []
    for tab in book["tabs"]:
        raw, fmt, fx = tab["raw"], tab["formatted"], tab["formula"]
        for i in range(max(len(raw), len(fmt), len(fx))):
            out.append(("snapshot_demo.json", book["snapshot_ts"], tab["title"], tab["index"], i + 1,
                        cells(raw[i]), cells(fmt[i]), cells(fx[i])))
    return out


@pytest.fixture(scope="module")
def bronze(spark):
    return spark.createDataFrame(bronze_rows(make_workbook(seed=7)), BRONZE)


@pytest.fixture(scope="module")
def silver(bronze):
    # row_rules=False: the real sheet's rules listed by tab and row (work money, one-offs, formula errors)
    # would hit unrelated rows in the demo's tabs of the same name. The demo needs none of them: work money
    # is marked in the Note column and the balance formulas are right.
    df = build_silver(bronze, row_rules=False).cache()
    df.count()
    return df


def test_same_seed_same_workbook():
    assert make_workbook(seed=7) == make_workbook(seed=7)
    assert make_workbook(seed=7) != make_workbook(seed=8)


def test_looks_like_the_real_workbook():
    book = make_workbook(seed=7)
    titles = [t["title"] for t in book["tabs"]]
    assert titles[0] == "11/26" and titles[-3] == "8/25" and titles[-2:] == ["EMPTY2", "EMPTY"]
    assert "6/26" not in titles and "12/25" not in titles            # home in June and December: no tab
    headers = {tuple(t["raw"][0]) for t in book["tabs"]}
    assert headers == {tuple(h) for h in LAYOUTS.values()}             # all three column layouts (issue 2)

    latest = book["tabs"][0]
    assert sum(1 for r in latest["raw"] if len(r) > 1 and r[1] == "") >= 40   # balance formula filled down
    assert latest["raw"][-2][3] == "Total" and latest["formula"][-2][4].startswith("=SUM(E2:")


def test_real_pipeline_cleans_it(silver):
    results = data_tests(silver, row_rules=False)
    errors = {k: v for k, v in results.items() if v["severity"] == "error" and v["failures"]}
    assert errors == {}
    assert results["balance_unexplained"]["failures"] == 0             # every Remaining formula adds up
    checked = balance_check(silver, row_rules=False).filter("drift IS NOT NULL").count()
    assert checked == 13                                                # every tab but the first has Remaining


def test_every_kind_of_mess_shows_up(silver):
    fixes = {r.date_fix for r in silver.select("date_fix").distinct().collect()}
    assert {"serial:as_is", "text:as_is", "serial:swapped", "serial:previous_month"} <= fixes
    kinds = {r.txn_kind for r in silver.select("txn_kind").distinct().collect()}
    assert kinds == {"expense", "opening_balance", "funding", "income", "refund", "adjustment"}
    count = lambda where: silver.filter(where).count()
    assert count("txn_kind = 'expense' AND NOT category <=> category_raw") > 0   # fixed by majority vote
    assert count("is_reimbursable") > 0 and count("is_one_off") > 0 and count("excluded_in_sheet") > 0
    assert count("item_raw IS NULL AND txn_kind = 'expense'") == 1     # one purchase with no name typed
    spellings = silver.groupBy("item_clean").agg({"item_raw": "approx_count_distinct"}).collect()
    assert sum(1 for r in spellings if r[1] > 1) >= 5                   # "Chicken Rice" / "chicken rice" (issue 10)
    assert count("source_tab = '11/26' AND payment_method IS NOT NULL") == 0  # column gone in newer tabs


def test_spending_has_the_real_shape(silver):
    living = silver.filter("txn_kind = 'expense' AND NOT is_one_off AND NOT is_reimbursable")
    food = living.filter("category = 'Food'").count() / living.count()
    assert 0.65 < food < 0.85                                           # real: about three quarters food
    per_day = living.groupBy("txn_date").count().selectExpr(
        "avg(count) AS all_days",
        "avg(CASE WHEN dayofweek(txn_date) IN (1, 7) THEN count END) AS weekend",
        "avg(CASE WHEN dayofweek(txn_date) IN (4, 5) THEN count END) AS midweek").first()
    assert 3.0 < per_day.all_days < 4.6                                 # real: about 3.8 a day
    assert per_day.weekend > per_day.midweek


def test_real_sheet_rules_would_misfire_on_the_demo(bronze, silver):
    # Why the switch exists: with the real sheet's row rules on, rows in the demo's same-named tabs get
    # flagged as one-offs or work money although nothing in them says so.
    real_rules = build_silver(bronze)
    flagged = lambda df: df.filter("is_one_off OR is_reimbursable").count()
    assert flagged(real_rules) > flagged(silver)


def test_gold_tables_agree(silver):
    fact, dates = fact_transaction(silver), dim_date(silver)
    results = gold_tests(fact, daily_living_spend(fact, dates), monthly_summary(fact, dates))
    assert {k: v["failures"] for k, v in results.items()} == {k: 0 for k in results}
    months = {r.m for r in dates.filter("is_tracked").selectExpr("month(date) AS m").distinct().collect()}
    assert 6 not in months and 12 not in months                         # "no data", not S$0
