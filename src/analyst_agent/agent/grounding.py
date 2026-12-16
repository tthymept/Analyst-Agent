"""Is every number in the answer backed by a query result? (Phase 4 step 3)

The prompt tells the model to copy numbers from run_sql results and never compute them itself. This checks
it in code, after the fact: each number written in the answer must appear in a result (to the cent, or
rounded the way the answer rounds it), in the question, or in a result's dates. What's left over is
reported as unsupported, so the app can flag it. It flags; it doesn't block.

Always allowed, because they're context, not figures: small whole numbers (0 to 10: "top 3", "2 queries")
and years (1990 to 2100, not written as money: "January–May 2026", but not "S$2026"). A made-up small
count would slip through; that's the trade-off for not flagging every ordinary answer.
"""

from __future__ import annotations

import re

SMALL = 10
YEARS = range(1990, 2101)
_NUMBER = r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?"


def numbers_in(text: str) -> list[float]:
    """Every number written in the text: 'S$1,234.56' -> 1234.56, '68.7%' -> 68.7, '212 times' -> 212."""
    return [float(n.replace(",", "")) for n in re.findall(_NUMBER, text)]


def number_found(expected: float, found: list[float], decimals: int = 2) -> bool:
    """Exact to the cent, or rounded to whole dollars for amounts of 100 or more. When the expected value
    has fewer decimals (68.7), a more precise answer (68.66) is rounded to match before comparing."""
    return any(abs(f - expected) <= 0.011 or round(f, decimals) == expected
               or (abs(expected) >= 100 and f == round(expected)) for f in found)


def numbers_in_results(results: list[dict]) -> list[float]:
    """Every number in every cell: '720.81', '2026-03-01' (-> 2026, 3, 1), '["chicken rice"]'; plus row counts."""
    found = []
    for result in results:
        rows = result.get("rows") or []
        found.append(float(len(rows)))
        for row in rows:
            for cell in row:
                if cell is not None:
                    found += numbers_in(str(cell).replace("-", " "))  # dates split into year, month, day
                    try:
                        found.append(float(cell))                     # negatives and plain numbers as they are
                    except (TypeError, ValueError):
                        pass
    return found


def unsupported_numbers(answer: str, results: list[dict], question: str = "") -> list[str]:
    """The numbers in the answer, as written, that no result backs up."""
    allowed = numbers_in_results(results) + numbers_in(question)
    allowed += [abs(n) for n in allowed]  # "S$12.50 less" for a result of -12.5
    out = []
    for match in re.finditer(_NUMBER, answer):
        written = match.group()
        value = float(written.replace(",", ""))
        if value.is_integer() and 0 <= value <= SMALL:
            continue
        as_money = answer[max(0, match.start() - 2):match.start()].endswith(("$", "$ "))
        if value.is_integer() and int(value) in YEARS and "," not in written and not as_money:
            continue
        decimals = len(written.split(".")[1]) if "." in written else 0
        if not number_found(abs(value), [abs(a) for a in allowed], decimals):
            out.append(written)
    return out
