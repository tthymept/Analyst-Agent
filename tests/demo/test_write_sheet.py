"""Writing the fake workbook to Google Sheets (Phase 3 step 11b), checked without a network:
the requests must carry every cell with its type, and the script must refuse anything but a demo sheet.
"""

import copy
import json
import re

import pytest

from analyst_agent.demo.fake_sheet import make_workbook
from analyst_agent.demo.write_sheet import (DATE_FORMAT, cell, check_target, differences, fill_tab, rebuild_tabs,
                                            with_about)
from analyst_agent.transform import rules


def shown(c: dict):
    """What the Sheets API's FORMULA render would return for a cell written this way."""
    v = c.get("userEnteredValue", {})
    return v.get("formulaValue", v.get("stringValue", v.get("numberValue", "")))


def test_cells_keep_their_type():
    assert cell("13/1", "13/1", True) == {"userEnteredValue": {"stringValue": "13/1"}}   # text date stays text
    date = cell(46023, 46023, True)
    assert date["userEnteredValue"] == {"numberValue": 46023}
    assert date["userEnteredFormat"]["numberFormat"] == DATE_FORMAT
    assert cell(4.7, "=3.5+1.2", False)["userEnteredValue"] == {"formulaValue": "=3.5+1.2"}
    assert cell("", "", False) == {}


def test_every_tab_is_written_cell_for_cell():
    book = make_workbook(seed=7)
    for i, tab in enumerate(book["tabs"]):
        request = fill_tab(100 + i, tab)["updateCells"]
        assert request["start"]["sheetId"] == 100 + i
        assert [[shown(c) for c in row["values"]] for row in request["rows"]] == tab["formula"]
        assert len(json.dumps(request)) < 2_000_000                     # well under the API's request size limit


def test_about_tab_comes_first_and_the_pipeline_skips_it():
    book = make_workbook(seed=7)
    written = with_about(book, seed=7)
    assert [t["title"] for t in written["tabs"]] == ["About"] + [t["title"] for t in book["tabs"]]
    assert [t["index"] for t in written["tabs"]] == list(range(len(written["tabs"])))
    assert "made up" in written["tabs"][0]["raw"][0][0] and "seed 7" in json.dumps(written["tabs"][0])
    assert not re.match(rules.MONTH_TAB_PATTERN, "About")              # silver reads month tabs only
    rows = fill_tab(1, written["tabs"][0])["updateCells"]["rows"]
    assert [[shown(c) for c in row["values"]] for row in rows] == written["tabs"][0]["formula"]


def test_tabs_are_rebuilt_in_order():
    requests, ids = rebuild_tabs(["11/26", "10/26", "EMPTY"], old_ids=[0, 5])
    assert requests[0]["addSheet"]["properties"]["sheetId"] == 6        # the placeholder
    assert [r["deleteSheet"]["sheetId"] for r in requests[1:3]] == [0, 5]
    added = [r["addSheet"]["properties"] for r in requests[3:6]]
    assert [(p["title"], p["index"], p["sheetId"]) for p in added] == [("11/26", 0, 7), ("10/26", 1, 8), ("EMPTY", 2, 9)]
    assert requests[-1] == {"deleteSheet": {"sheetId": 6}} and ids == [7, 8, 9]


def test_refuses_anything_but_a_demo_sheet():
    check_target("Demo money tracker (synthetic)", "abc", "xyz")
    with pytest.raises(SystemExit):
        check_target("Demo money tracker (synthetic)", "xyz", "xyz")    # the real sheet's id
    with pytest.raises(SystemExit):
        check_target("Money Tracker", "abc", "xyz")                     # not named as a demo


def test_read_back_check_can_fail():
    book = make_workbook(seed=7)
    pulled = copy.deepcopy(book)
    raw = pulled["tabs"][0]["raw"]
    r, c = next((r, c) for r in range(1, len(raw)) for c, v in enumerate(raw[r]) if isinstance(v, float))
    raw[r][c] += 0.004
    assert differences(book, pulled) == []                              # rounding to the cent is not a difference
    pulled["tabs"][1]["formula"][3][1] = "something else"
    pulled["tabs"][2]["raw"].pop()
    assert len(differences(book, pulled)) >= 2
    pulled["tabs"].reverse()
    assert differences(book, pulled)[0].startswith("tabs:")
