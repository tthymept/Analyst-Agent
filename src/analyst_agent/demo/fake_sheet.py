"""A fake money-tracker workbook for the public demo (Phase 3 step 11a).

It copies how the real sheet *behaves*, not what's in it: how often each kind of purchase happens, which
days are busier, how often items repeat, and every kind of mess the pipeline cleans (the 13 issues in the
project plan). Those rates were rounded from the real sheet on 15 Dec 2026, from counts and shares only.
Prices, items, people's names, the allowance, the fees and the exact travel days are made up.

`make_workbook(seed)` returns the same dict as `ingest.pull_sheet.fetch_snapshot`, so the real pipeline
reads it unchanged. Step 11b writes it to a Google Sheet. To look at one:

    uv run python -m analyst_agent.demo.fake_sheet --seed 7 --out data/demo/fake_sheet.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------- the shape (from the real sheet)

# Purchases per tracked day, by category (real: about 3.8 a day, three quarters of them food).
DAILY_RATE = {"Food": 2.8, "Travel": 0.4, "Others": 0.3}
# Weekends and Mondays/Tuesdays/Fridays are busier than mid-week (real: Sat-Sun about 1.1x, Wed-Thu 0.85x).
WEEKDAY_FACTOR = {0: 0.95, 1: 1.0, 2: 0.88, 3: 0.85, 4: 1.0, 5: 1.1, 6: 1.12}  # Monday = 0
# Regular bills, as days between them (real: laundry about weekly, air-con credit every ~12 days).
EVERY_N_DAYS = {"Laundry": 7, "Air-Con": 12, "Haircut": 65}
REGULAR_SHARE = 0.55          # share of food and travel bought from the usual few items (real: about half)

# The mess, per typed date or per row (real rates, rounded).
TEXT_DATE = 0.05              # a date typed as text "13/1" instead of a real date (issue 4)
SWAPPED_DATE = 0.01           # day and month swapped: 6 Jan stored as 1 Jun (issue 4)
SPELLING_VARIANT = 0.15       # "Chicken Rice" typed as "chicken rice " or "Chicken-Rice" (issue 10)
WRONG_CATEGORY = 0.012        # a regular item filed under the wrong category (issue 9)
FORMULA_AMOUNT = 0.01         # an amount typed as a sum, "=3.5+1.2" (issue 6)
EXPENSE_NOTE = 0.011          # a free-text note on a purchase

# Money in and other rare rows, per tab (real: corrections 0.36, paybacks 0.43, other income 0.5,
# split bills 0.14, work money 0.9 pairs paid out and paid back).
PER_TAB = {"correction": 0.36, "payback": 0.43, "income": 0.5, "split": 0.14, "work_pair": 0.9}

# Month tabs as (year, month, first day, last day). The real sheet's rhythm: a semester from late July to
# late November, home in December and June, a short break mid-semester. Days are moved by up to 3 at
# random, so the demo doesn't give away real travel dates. Day 0 or less means the previous month.
CALENDAR = [
    (2025, 8, -6, 31), (2025, 9, 1, 26), (2025, 10, 5, 31), (2025, 11, 1, 27),
    (2026, 1, 6, 31), (2026, 2, 1, 28), (2026, 3, 1, 31), (2026, 4, 1, 30), (2026, 5, 1, 8),
    (2026, 7, 27, 31), (2026, 8, 1, 31), (2026, 9, 1, 30), (2026, 10, 1, 31), (2026, 11, 1, 28),
]
SEMESTER_STARTS = {(2025, 8), (2026, 1), (2026, 8)}  # tuition and hall fee paid in these tabs

# The three column layouts the real sheet went through (issue 2). Header text copied exactly, typos included.
LAYOUTS = {
    "first": ["Date", "List", "Payment Method", "Type", "Income", "Expense(SGD)", "Expense(THB) (x25.17)",
              "Note", "Daily Expense", "Daily Expense(THB)"],
    "payment": ["Date", "List", "Payment Method", "Type", "Income(SGD)", "Expense(SGD)", "Expense(THB)",
                "Remaining (SGD)", "Remianing (THB)", "Note", "Daily Expense", "Daily Expense(THB)"],
    "latest": ["Date", "List", "Type", "Income(SGD)", "Expense(SGD)", "Expense(THB)", "Remaining (SGD)",
               "Remianing (THB)", "Note", "Daily Expense", "Daily Expense(THB)"],
}
KEYS = {"Date": "date", "List": "item", "Payment Method": "payment", "Type": "category", "Note": "note",
        "Daily Expense": "daily", "Daily Expense(THB)": "daily_thb", "Remaining (SGD)": "remaining",
        "Remianing (THB)": "remaining_thb", "Income": "income", "Income(SGD)": "income",
        "Expense(SGD)": "expense", "Expense(THB)": "expense_thb", "Expense(THB) (x25.17)": "expense_thb"}

# ---------------------------------------------------------------------------- the content (made up)

# Usual items: (name, category, prices it's usually bought at). Generic Singapore student prices.
REGULARS = [
    ("Chicken Rice", "Food", [3.5, 4.0, 4.5]), ("Economic Rice", "Food", [3.8, 4.2, 4.6, 5.0]),
    ("Kopi", "Food", [1.3, 1.5]), ("Teh Peng", "Food", [1.6, 1.8]), ("Ban Mian", "Food", [4.5, 5.0]),
    ("Nasi Lemak", "Food", [3.5, 4.0]), ("Kaya Toast Set", "Food", [3.2, 3.8]), ("Mala", "Food", [9.0, 11.5, 13.0]),
    ("Yong Tau Foo", "Food", [5.0, 5.6, 6.2]), ("Bubble Tea", "Food", [3.9, 4.5, 5.2]),
    ("MRT", "Travel", [1.19, 1.49, 1.79, 2.09]), ("Bus", "Travel", [1.09, 1.39]),
]
TAIL_FOOD = ["Ramen", "Sushi", "Pizza", "Burger", "Dim Sum", "Thai Basil Rice", "Pho", "Laksa", "Hotpot",
             "Korean BBQ", "Bibimbap", "Prata", "Satay", "Curry Rice", "Bento", "Bread", "Ice Cream", "Fruit",
             "Snacks", "Coffee", "Waffle", "Fried Rice", "Hor Fun", "Duck Rice", "Roti John", "Wonton Mee"]
PLACES = ["", "", "", " @ canteen 2", " @ north spine", " @ Jurong Point", " @ Bugis", " @ Clementi",
          " w/ friends", " (late night)", " @ hall", " @ Orchard"]
TAIL_TRAVEL = [("Grab", 8, 22), ("Taxi", 10, 25), ("Grab to airport", 25, 35)]
OTHERS = [("Groceries", 6, 28), ("Toiletries", 4, 15), ("Stationery", 2, 9), ("Printing", 0.5, 4),
          ("Shopee order", 8, 40), ("Medicine", 5, 18), ("Movie ticket", 11, 15), ("Gym day pass", 3, 6),
          ("Phone case", 8, 20), ("Umbrella", 6, 12), ("Water bottle", 9, 20), ("Gift for friend", 10, 35)]
BILLS = {"Laundry": ("Laundry", [2.5, 2.5, 4.5]), "Air-Con": ("Air-Con", [10.0, 15.0, 20.0]),
         "Haircut": ("Haircut", [12.0, 15.0])}
FRIENDS = ["Alex", "Jamie", "Priya", "Ken", "Mei", "Sam", "Nadia", "Tom"]  # invented people
WORK = [("Club event snacks", "Others"), ("Hall decorations", "Others"), ("Orientation supplies", "Others"),
        ("Club printing", "Others"), ("Committee lunch", "Food")]
NOTES = ["with friends", "exam week", "treat", "late night", "birthday", "forgot to log yesterday"]

ALLOWANCE, LOW_BALANCE = 1400.0, 350.0   # family money tops the balance up when it runs low
TUITION, HALL_FEE = 3850.0, 2120.0
FIRST_BALANCE = 600.0


# ---------------------------------------------------------------------------- simulate

@dataclass
class Row:
    """One sheet row before it's laid out: what was bought, and how it was typed."""
    day: dt.date
    item: str = ""
    category: str = ""
    income: float | None = None
    expense: float | None = None
    note: str = ""
    payment: str = ""
    expense_formula: str = ""     # "=3.5+1.2" when the amount was typed as a sum
    opening: bool = False         # the tab's first row: money carried over from last month


@dataclass
class Tab:
    title: str
    layout: str
    first: dt.date
    last: dt.date
    rows: list[Row] = field(default_factory=list)
    rate: float = 25.0            # hard-coded SGD -> THB rate in the formulas (issue 8)


def money(x: float) -> float:
    return round(x + 1e-9, 2)


def price(rng: random.Random, lo: float, hi: float) -> float:
    return money(round(rng.uniform(lo, hi) * 10) / 10)  # hawker prices end in 0.1s


def spelled(rng: random.Random, name: str) -> str:
    if rng.random() >= SPELLING_VARIANT:
        return name
    return rng.choice([name.lower(), name + " ", name.replace(" ", "-"), name.upper() if len(name) <= 4 else name.lower() + " "])


def poisson(rng: random.Random, mean: float) -> int:
    """Count of events with the given average (Knuth's method; fine for small means)."""
    limit, k, p = 2.718281828459045 ** -mean, 0, 1.0
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def shifted(base: dt.date, days: int) -> dt.date:
    return base + dt.timedelta(days=days)


def calendar(rng: random.Random) -> list[Tab]:
    tabs = []
    for i, (y, m, first, last) in enumerate(CALENDAR):
        start = dt.date(y, m, 1)
        end = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
        first_day = shifted(start, first - 1 + rng.randint(-3, 3)) if first != 1 else start
        last_day = min(end, shifted(start, last - 1 + rng.randint(-3, 3))) if last < end.day else end
        if first_day > last_day:
            first_day = last_day
        layout = "first" if i == 0 else "payment" if (y, m) <= (2026, 2) else "latest"
        tabs.append(Tab(f"{m}/{y % 100}", layout, max(first_day, shifted(start, -10)), last_day,
                        rate=round(rng.uniform(24.4, 26.2), 2)))
    return tabs


def purchases(rng: random.Random, day: dt.date, due: dict[str, dt.date]) -> list[Row]:
    rows = []
    factor = WEEKDAY_FACTOR[day.weekday()]
    for category, rate in DAILY_RATE.items():
        for _ in range(poisson(rng, rate * factor)):
            regulars = [r for r in REGULARS if r[1] == category]
            if regulars and rng.random() < REGULAR_SHARE:
                name, cat, prices = rng.choice(regulars)
                if rng.random() < WRONG_CATEGORY / REGULAR_SHARE:
                    cat = rng.choice(["Travel", "Others"] if cat == "Food" else ["Food"])
                rows.append(Row(day, spelled(rng, name), cat, expense=rng.choice(prices)))
            elif category == "Food":
                name = rng.choice(TAIL_FOOD) + rng.choice(PLACES)
                rows.append(Row(day, name, "Food", expense=price(rng, 3.0, 16.0)))
            elif category == "Travel":
                name, lo, hi = rng.choice(TAIL_TRAVEL)
                rows.append(Row(day, name, "Travel", expense=price(rng, lo, hi)))
            else:
                name, lo, hi = rng.choice(OTHERS)
                rows.append(Row(day, name, "Others", expense=price(rng, lo, hi)))
    for category, every in EVERY_N_DAYS.items():
        if day >= due[category]:
            name, prices = BILLS[category]
            rows.append(Row(day, spelled(rng, name), category, expense=rng.choice(prices)))
            due[category] = shifted(day, every + rng.randint(-2, 2))
    if day.day == 12:
        rows.append(Row(day, "Phone plan", "Internet", expense=20.0))
    if day.day == 20 and day.month % 3 == 0:
        rows.append(Row(day, "Music subscription", "Subscription", expense=10.98))  # not a known category
    rng.shuffle(rows)
    return rows


def rare_rows(rng: random.Random, tab: Tab, by_day: dict[dt.date, list[Row]]) -> None:
    """Money in, corrections, split bills and work money, dropped onto random days of the tab."""
    days = sorted(by_day)

    def add(row_for_day) -> None:
        day = rng.choice(days)
        by_day[day].append(row_for_day(day))

    for _ in range(poisson(rng, PER_TAB["correction"])):
        amount = price(rng, 0.3, 6.0)
        side = {"expense": amount} if rng.random() < 0.6 else {"income": amount}
        add(lambda d: Row(d, "Correction", "", **side))
    for _ in range(poisson(rng, PER_TAB["payback"])):
        friend = rng.choice(FRIENDS)
        name = rng.choice([f"{friend} paid back", f"{friend} (dinner)", f"From {friend}"])
        amount = price(rng, 4.0, 25.0)
        add(lambda d: Row(d, name, "*Income*", income=amount))
    for _ in range(poisson(rng, PER_TAB["income"])):
        name, amount = rng.choice([("Interest", money(rng.uniform(0.05, 0.6))), ("Cashback", price(rng, 0.5, 3.0)),
                                   ("Cash back", price(rng, 0.5, 3.0)), ("Birthday gift", price(rng, 20, 50))])
        add(lambda d: Row(d, name, "*Income*", income=amount))
    for _ in range(poisson(rng, PER_TAB["split"])):
        total = price(rng, 30, 80)
        add(lambda d: Row(d, "Group dinner (split)", "Food", expense=total, income=money(total * rng.choice([0.5, 0.75]))))
    for _ in range(poisson(rng, PER_TAB["work_pair"])):
        item, cat = rng.choice(WORK)
        amount, event = price(rng, 10, 80), rng.choice(["CNY", "orientation", "hall night", "club fair"])
        paid = rng.choice(days)
        by_day[paid].append(Row(paid, item, cat, expense=amount, note=f"Reimb - {event}"))
        back = days[min(len(days) - 1, days.index(paid) + rng.randint(2, 10))]
        by_day[back].append(Row(back, "Club payback", "*Income*", income=amount, note="reimb"))


def simulate(rng: random.Random, tabs: list[Tab]) -> None:
    balance = FIRST_BALANCE
    due = {c: tabs[0].first + dt.timedelta(days=rng.randint(0, n)) for c, n in EVERY_N_DAYS.items()}
    for i, tab in enumerate(tabs):
        by_day = {tab.first + dt.timedelta(days=k): [] for k in range((tab.last - tab.first).days + 1)}
        for day in by_day:
            by_day[day] = purchases(rng, day, due)
        rare_rows(rng, tab, by_day)
        days = sorted(by_day)
        def on(k: int) -> dt.date:
            return days[min(len(days) - 1, k)]

        if (int("20" + tab.title.split("/")[1]), int(tab.title.split("/")[0])) in SEMESTER_STARTS:
            by_day[on(1)] += [Row(on(1), "Tuition + hall money from Fam", "*Income*", income=TUITION + HALL_FEE),
                              Row(on(1), "Hall fee", "Others", expense=HALL_FEE, payment="Bank")]
            by_day[on(12)].append(Row(on(12), "Tuition Fee", "Others", expense=TUITION, payment="Bank"))

        if i == 0:  # the first tab has no carried-over balance: it starts with a purchase, like the real one
            by_day[days[0]].insert(0, Row(days[0], "Grab from airport", "Travel", expense=price(rng, 25, 35)))
        else:
            tab.rows.append(Row(days[0], rng.choice(["Start", "Monthly Start", "Remaining"]), "*Income*",
                                income=money(balance), opening=True))
        for day in days:
            for row in by_day[day]:
                if row.expense and balance - row.expense < LOW_BALANCE and row.expense < HALL_FEE:
                    tab.rows.append(Row(day, "Allowance from Fam", "*Income*", income=ALLOWANCE))
                    balance += ALLOWANCE
                balance += (row.income or 0) - (row.expense or 0)
                tab.rows.append(row)
        for row in tab.rows:
            if row.expense and not row.expense_formula and rng.random() < FORMULA_AMOUNT:
                part = money(round(row.expense * rng.uniform(0.3, 0.7), 1))
                row.expense_formula = f"={part}+{money(row.expense - part)}"
            if row.category not in ("*Income*", "") and not row.note and rng.random() < EXPENSE_NOTE:
                row.note = rng.choice(NOTES)
            if tab.layout != "latest" and not row.payment and not row.opening:
                row.payment = rng.choices(["Bank", "Cash", ""], [70, 27, 3])[0]
    # One purchase whose name was never typed, as in the real sheet.
    nameless = rng.choice([r for r in tabs[len(tabs) // 2].rows if r.category == "Food"])
    nameless.item = ""


# ---------------------------------------------------------------------------- lay out as a sheet

def serial(d: dt.date) -> int:
    """Google Sheets date serial: days since 1899-12-30."""
    return (d - dt.date(1899, 12, 30)).days


def letter(i: int) -> str:
    return chr(ord("A") + i)


def lay_out(rng: random.Random, tab: Tab, is_latest: bool, stale_exclusions: list[int]) -> tuple[dict, list[int]]:
    """Rows -> raw / formatted / formula grids, the way the Sheets API returns them."""
    header = LAYOUTS[tab.layout]
    col = {KEYS[h]: i for i, h in enumerate(header)}
    X, I = letter(col["expense"]), letter(col["income"])
    R = letter(col["remaining"]) if "remaining" in col else None
    raw, fmt, fx = [list(header)], [list(header)], [list(header)]
    balance, exclusions, day_start = 0.0, [], 2

    def put(cells: dict, key: str, value, formula: str = "", shown: str | None = None) -> None:
        if key in col:
            cells[key] = (value, formula, str(value) if shown is None else shown)

    for k, row in enumerate(tab.rows):
        n = k + 2
        cells: dict = {}
        first_of_day = k == 0 or tab.rows[k - 1].day != row.day
        last_of_day = k == len(tab.rows) - 1 or tab.rows[k + 1].day != row.day
        if first_of_day:
            day_start = n
            d, roll = row.day, rng.random()
            if roll < TEXT_DATE:
                put(cells, "date", f"{d.day}/{d.month}")
            elif roll < TEXT_DATE + SWAPPED_DATE and d.day <= 12 and d.day != d.month:
                swapped = dt.date(d.year, d.day, d.month)
                put(cells, "date", serial(swapped), shown=f"{swapped.day}/{swapped.month}/{swapped.year}")
            else:
                put(cells, "date", serial(d), shown=f"{d.day}/{d.month}/{d.year}")
        put(cells, "item", row.item)
        put(cells, "payment", row.payment)
        put(cells, "category", row.category)
        put(cells, "note", row.note)
        income, expense = row.income or 0.0, row.expense or 0.0
        put(cells, "income", row.income if row.income is not None else "")
        put(cells, "expense", row.expense if row.expense is not None else "", row.expense_formula)
        put(cells, "expense_thb", money(expense * tab.rate), f"={X}{n}*{tab.rate}")
        if R and row.opening and tab.layout == "latest":   # balance typed in, no income cell
            put(cells, "income", "")
            put(cells, "remaining", money(income))
            balance = income
        elif R and k == 0:
            balance = income - expense
            put(cells, "remaining", money(balance), f"={I}{n}-{X}{n}")
        elif R:
            balance += income - expense
            put(cells, "remaining", money(balance), f"={R}{n - 1}-{X}{n}+{I}{n}")
        if R:
            put(cells, "remaining_thb", money(balance * tab.rate), f"={R}{n}*{tab.rate}")
        if last_of_day:
            day_total = money(sum(r.expense or 0 for r in tab.rows[day_start - 2:n - 1]))
            put(cells, "daily", day_total, f"=SUM({X}{day_start}:{X}{n})")
            put(cells, "daily_thb", money(day_total * tab.rate), f"={letter(col['daily'])}{n}*{tab.rate}")
        if row.expense and (row.expense >= HALL_FEE or "reimb" in row.note.lower()):
            exclusions.append(n)  # the rows I subtract by hand in the Total formula (issue 11)
        add_row(raw, fmt, fx, header, col, cells)

    last = len(tab.rows) + 1
    if is_latest:  # the current month has its balance formula filled down in advance
        for n in range(last + 1, last + 41):
            cells = {}
            put(cells, "expense_thb", 0.0, f"={X}{n}*{tab.rate}")
            if R:
                put(cells, "remaining", money(balance), f"={R}{n - 1}-{X}{n}+{I}{n}")
                put(cells, "remaining_thb", money(balance * tab.rate), f"={R}{n}*{tab.rate}")
            add_row(raw, fmt, fx, header, col, cells)
        last += 40

    # Total and average rows (issue 5). The latest tab's Total was copied from last month, row numbers
    # and all, so it subtracts the wrong rows: why `excluded_in_sheet` is only kept for comparison.
    subtract = stale_exclusions if is_latest else exclusions
    total = money(sum(r.expense or 0 for r in tab.rows)
                  - sum(tab.rows[k - 2].expense or 0 for k in subtract if 2 <= k <= len(tab.rows) + 1))
    cells = {}
    put(cells, "income", "Total")
    put(cells, "expense", total, f"=SUM({X}2:{X}{last})" + "".join(f"-{X}{k}" for k in subtract))
    add_row(raw, fmt, fx, header, col, cells)
    days = (tab.last - tab.first).days + 1
    cells = {}
    put(cells, "income", "Avg")
    put(cells, "expense", money(total / days), f"={X}{last + 1}/{days}")
    add_row(raw, fmt, fx, header, col, cells)
    return {"raw": raw, "formatted": fmt, "formula": fx}, exclusions


def add_row(raw: list, fmt: list, fx: list, header: list, col: dict, cells: dict) -> None:
    """One row in all three renders. The Sheets API leaves out trailing blank cells, so do we."""
    width = max((col[k] for k in cells), default=-1) + 1
    r, f, x = [""] * width, [""] * width, [""] * width
    for key, (value, formula, shown) in cells.items():
        i = col[key]
        r[i], f[i], x[i] = value, "" if value == "" else shown, formula or value
    raw.append(r)
    fmt.append(f)
    fx.append(x)


# ---------------------------------------------------------------------------- the workbook

def make_workbook(seed: int = 7, snapshot_ts: str = "2026-12-15T00:00:00+00:00") -> dict:
    """The whole fake workbook, newest tab first, then the two blank templates, like the real one."""
    rng = random.Random(seed)
    tabs = calendar(rng)
    simulate(rng, tabs)

    grids, exclusions = [], []
    for i, tab in enumerate(tabs):
        grid, exclusions = lay_out(rng, tab, i == len(tabs) - 1, exclusions)
        grids.append((tab.title, grid))
    grids.reverse()
    templates = [("EMPTY2", LAYOUTS["latest"]), ("EMPTY", LAYOUTS["payment"])]
    grids += [(title, {"raw": [list(h)], "formatted": [list(h)], "formula": [list(h)]}) for title, h in templates]

    return {
        "snapshot_ts": snapshot_ts,
        "spreadsheet_id": "demo",
        "spreadsheet_title": "Demo money tracker (synthetic)",
        "tabs": [{"title": title, "index": i, **grid} for i, (title, grid) in enumerate(grids)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Write a fake money-tracker workbook as snapshot JSON.")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default="data/demo/fake_sheet.json")
    args = parser.parse_args()
    book = make_workbook(args.seed)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding="utf-8")
    rows = sum(len(t["raw"]) for t in book["tabs"])
    print(f"Wrote {args.out}: {len(book['tabs'])} tabs, {rows} rows (seed {args.seed})")


if __name__ == "__main__":
    main()
