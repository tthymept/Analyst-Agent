"""The chart is picked from the result's shape alone (Phase 4 step 4b). Made-up values."""

from types import SimpleNamespace as Q

from analyst_agent.charts import chart_for, kind_of, pick_chart, show_number


def test_column_kinds_are_read_from_string_values():
    assert kind_of(["2026-03-01", "2026-04-01"]) == "date"
    assert kind_of(["720.81", None, "12"]) == "number"
    assert kind_of(["1", "2"]) == "integer"
    assert kind_of(["mala", "laksa"]) == "text"
    assert kind_of([None, ""]) == "text"


def test_one_row_of_numbers_is_a_big_number():
    chart = pick_chart(["living_spend", "tracked_days"], [["737.1", "31"]])
    assert chart.kind == "metric" and chart.y == ["living_spend", "tracked_days"] and chart.rows == [[737.1, 31.0]]


def test_months_and_amounts_are_bars_over_time_in_date_order():
    # bars, not a line: a month with no data must show as a gap, not be bridged
    chart = pick_chart(["month", "living_spend"], [["2026-04-01", "769.62"], ["2026-03-01", "737.1"]])
    assert chart.kind == "column" and chart.x == "month" and chart.y == ["living_spend"]
    assert chart.rows == [["2026-03", 737.1], ["2026-04", 769.62]]


def test_a_month_with_no_data_is_an_empty_slot_not_zero():
    rows = [["2025-11-01", "700"], ["2026-01-01", "650"], ["2025-10-01", "800"]]   # December missing
    chart = pick_chart(["month", "living_spend"], rows)
    assert chart.rows == [["2025-10", 800.0], ["2025-11", 700.0], ["2025-12", None], ["2026-01", 650.0]]


def test_a_long_daily_series_is_a_line():
    rows = [[f"2026-03-{d:02d}", "10"] for d in range(1, 32)] + [[f"2026-04-{d:02d}", "12"] for d in range(1, 15)]
    assert pick_chart(["txn_date", "living_spend"], rows).kind == "line"


def test_items_and_amounts_are_bars_in_the_query_order():
    rows = [["mala", "51.5"], ["laksa", "40"], ["pho", "38.2"]]
    chart = pick_chart(["item_clean", "total_spend"], rows)
    assert chart.kind == "bar" and chart.x == "item_clean" and [r[0] for r in chart.rows] == ["mala", "laksa", "pho"]


def test_a_study_year_number_works_as_a_label():
    chart = pick_chart(["study_year", "per_day"], [["1", "26.74"], ["2", "24.16"]])
    assert chart.kind == "bar" and chart.x == "study_year" and chart.y == ["per_day"]


def test_at_most_twenty_bars():
    rows = [[f"item {i}", str(i)] for i in range(30)]
    assert len(pick_chart(["item", "times"], rows).rows) == 20


def test_no_chart_when_the_shape_says_nothing():
    assert pick_chart(["item_raw"], [["mala"], ["laksa"]]) is None        # text only
    assert pick_chart(["note"], [["no data"]]) is None                    # one row, no number
    assert pick_chart([], []) is None


def test_the_last_chartable_query_wins():
    first = Q(columns=["month", "living_spend"], rows=[["2026-03-01", "1"], ["2026-04-01", "2"]])
    last = Q(columns=["item_raw"], rows=[["mala"]])                       # not chartable: falls back to the first
    assert chart_for([first, last]).kind == "column"


def test_numbers_are_shown_as_money_when_the_column_is_money():
    assert show_number("living_spend", 1234.5) == "S$1,234.50"
    assert show_number("tracked_days", 31.0) == "31"
    assert show_number("share_pct", 67.83) == "67.83"
