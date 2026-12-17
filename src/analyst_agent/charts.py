"""Pick a chart from the shape of a query result (Phase 4 step 4b). The app draws it; this only decides.

The decision uses the result alone, never the question, so the model doesn't have to describe a chart:

  1 row of numbers                       -> big numbers ("metric")
  a date column + numbers, up to 40 rows -> bars in date order ("column"), with an empty slot for every
                                            month (or day) in between that has no data: a gap, never a line
                                            drawn through it, because no data is not S$0
  a date column + numbers, more rows     -> line chart over time (daily series)
  a text column + numbers, 2+ rows       -> bar chart, in the query's own order (at most 20 bars)
  a whole-number label + numbers         -> bar chart (study_year 1, 2 ...)
  anything else                          -> no chart; the answer and the table say enough

Values arrive as strings (both backends return text), so each column's kind is read from its values.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

MAX_BARS = 20
MAX_COLUMNS = 40  # date series up to this long are drawn as bars, so gaps stay visible
MONEY_WORDS = ("spend", "amount", "sgd", "total", "paid", "received", "income", "funding", "cost", "purchases")
_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?([ T].*)?$")


@dataclass
class Chart:
    kind: str                               # "metric", "column", "line" or "bar"
    x: str | None = None                    # the date or label column (line, bar)
    y: list[str] = field(default_factory=list)  # the number columns to draw
    columns: list[str] = field(default_factory=list)
    rows: list[list] = field(default_factory=list)  # the rows to draw, numbers as floats


def kind_of(values: list) -> str:
    """'date', 'number', 'integer' or 'text', from the non-empty values of one column."""
    present = [v for v in values if v not in (None, "")]
    if not present:
        return "text"
    if all(isinstance(v, str) and _DATE.match(v) for v in present):
        return "date"
    try:
        numbers = [float(v) for v in present]
    except (TypeError, ValueError):
        return "text"
    return "integer" if all(n.is_integer() for n in numbers) else "number"


def is_money(column: str) -> bool:
    return any(word in column.lower() for word in MONEY_WORDS)


def to_float(v):
    return None if v in (None, "") else float(v)


def pick_chart(columns: list[str], rows: list[list]) -> Chart | None:
    if not columns or not rows:
        return None
    kinds = [kind_of([r[i] if i < len(r) else None for r in rows]) for i in range(len(columns))]
    numeric = [i for i, k in enumerate(kinds) if k in ("number", "integer")]

    if len(rows) == 1:
        if not numeric:
            return None
        y = [columns[i] for i in numeric][:3]
        return Chart("metric", y=y, columns=y, rows=[[to_float(rows[0][i]) for i in numeric][:3]])

    label = next((i for i, k in enumerate(kinds) if k == "date"), None)
    kind = "column" if len(rows) <= MAX_COLUMNS else "line"
    if label is None:
        label = next((i for i, k in enumerate(kinds) if k == "text"), None)
        kind = "bar"
    if label is None and kinds[0] == "integer" and len(numeric) > 1:
        label, kind = 0, "bar"                      # study_year 1, 2 ... used as a label
    if label is None:
        return None
    y_cols = [i for i in numeric if i != label][:3]
    if not y_cols:
        return None
    if kind == "bar" and len(rows) > MAX_BARS:
        rows = rows[:MAX_BARS]
    picked = [[str(r[label])] + [to_float(r[i]) for i in y_cols] for r in rows]
    if kind in ("line", "column"):
        picked.sort(key=lambda r: r[0])
    if kind == "column":
        picked = with_gaps(picked)
    return Chart(kind, x=columns[label], y=[columns[i] for i in y_cols],
                 columns=[columns[label]] + [columns[i] for i in y_cols], rows=picked)


def with_gaps(rows: list[list]) -> list[list]:
    """Sorted [date, numbers...] rows with an empty row for each missing month (dates all on the 1st) or day,
    labelled YYYY-MM or YYYY-MM-DD. Left as they are if the dates can't be read or the span is over 60 slots."""
    try:
        dates = [dt.date.fromisoformat(str(r[0])[:10]) for r in rows]
    except ValueError:
        return rows
    monthly = all(d.day == 1 for d in dates)
    width = len(rows[0]) - 1
    by_date = {d: r[1:] for d, r in zip(dates, rows)}
    slots, d = [], min(dates)
    while d <= max(dates):
        slots.append(d)
        if len(slots) > 60:
            return rows
        d = (d.replace(year=d.year + d.month // 12, month=d.month % 12 + 1) if monthly
             else d + dt.timedelta(days=1))
    return [[s.strftime("%Y-%m" if monthly else "%Y-%m-%d")] + by_date.get(s, [None] * width) for s in slots]


def chart_for(queries: list) -> Chart | None:
    """The chart for an answer: from the last query whose result has a chartable shape."""
    for q in reversed(queries):
        chart = pick_chart(q.columns, q.rows)
        if chart:
            return chart
    return None


def label(column: str) -> str:
    """living_spend -> Living spend."""
    return column.replace("_", " ").strip().capitalize()


def show_number(column: str, value: float | None) -> str:
    if value is None:
        return "–"
    if is_money(column):
        return f"S${value:,.2f}"
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"
