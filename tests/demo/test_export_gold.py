"""The demo export (Phase 4 step 7): demo_gold only, every table, typed Parquet, and an as-of note. No network:
a fake client hands back Arrow data split over two chunks, like the warehouse does for bigger tables."""

import datetime as dt
import io
import json
from types import SimpleNamespace as NS

import pyarrow as pa
import pyarrow.ipc
import pyarrow.parquet as pq

from analyst_agent.demo import export_gold
from analyst_agent.demo.export_gold import SCHEMA, export


def arrow_bytes(table: pa.Table) -> bytes:
    sink = io.BytesIO()
    with pyarrow.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return sink.getvalue()


class FakeStatements:
    """Every table comes back in two chunks, the second fetched by index."""

    def __init__(self):
        self.statements = []
        self.blobs = {}

    def execute_statement(self, statement, **_):
        from databricks.sdk.service.sql import StatementState
        self.statements.append(statement)
        sid = str(len(self.statements))
        part = pa.table({"txn_date": [dt.date(2026, 11, 2), dt.date(2026, 11, 28)], "amount": [1.5, 2.25]})
        self.blobs[f"{sid}-0"], self.blobs[f"{sid}-1"] = arrow_bytes(part.slice(0, 1)), arrow_bytes(part.slice(1))
        link = NS(external_link=f"{sid}-0", next_chunk_index=1)
        return NS(statement_id=sid, status=NS(state=StatementState.SUCCEEDED), result=NS(external_links=[link]))

    def get_statement_result_chunk_n(self, sid, index):
        return NS(external_links=[NS(external_link=f"{sid}-{index}", next_chunk_index=None)])


def test_exports_demo_gold_only_every_table_typed(tmp_path):
    fake = FakeStatements()
    w = NS(statement_execution=fake)
    manifest = export(w, "wh", tmp_path, get=lambda url: fake.blobs[url])

    assert SCHEMA == "demo_gold"
    assert all(" workspace.demo_gold." in s for s in fake.statements)          # never the real gold
    assert sorted(manifest["rows"]) == ["daily_living_spend", "dim_date", "fact_transaction", "monthly_summary"]
    table = pq.read_table(tmp_path / "fact_transaction.parquet")
    assert table.num_rows == 2 and table.schema.field("txn_date").type == pa.date32()   # both chunks, dates kept
    note = json.loads((tmp_path / "export.json").read_text(encoding="utf-8"))
    assert note["source"] == "workspace.demo_gold" and note["latest_txn_date"] == "2026-11-28"


def test_schema_is_not_an_option():
    # The CLI takes only --out: nothing a caller passes can point it at the real gold.
    assert "schema" not in export_gold.export.__code__.co_varnames
