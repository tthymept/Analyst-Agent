"""Which sheet and which Volume each dataset uses (Phase 3 step 11c-3). No network."""

import pytest

from analyst_agent.ingest.pull_sheet import SHEET_ENV, snapshot_folder


def test_real_sheet_lands_where_it_always_did():
    assert SHEET_ENV["real"] == "SHEET_ID"
    assert snapshot_folder("workspace", "real") == "/Volumes/workspace/bronze/raw/google_sheets"


def test_demo_sheet_lands_in_its_own_volume():
    assert SHEET_ENV["demo"] == "DEMO_SHEET_ID"
    assert snapshot_folder("workspace", "demo") == "/Volumes/workspace/demo_bronze/raw/google_sheets"


def test_unknown_dataset_is_refused():
    with pytest.raises(ValueError):
        snapshot_folder("workspace", "Demo")
