"""Copy the demo gold tables out of Databricks as Parquet files (Phase 4 step 7, done early), for the public
website's DuckDB backend. It reads `demo_gold` only: the schema is fixed below, never taken from an option,
so my real `gold` can't be exported by mistake.

  uv run export-demo                     # -> data/demo_gold/<table>.parquet + export.json

Each table comes from the SQL warehouse in Arrow format (typed: dates stay dates), through the short-lived
download links Databricks returns, and is saved as Parquet. `export.json` records when, from where, how many
rows, and the newest transaction date, for the app's "data as of" label. Prints counts only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
import urllib.request
from pathlib import Path
from typing import Callable

import pyarrow as pa
import pyarrow.ipc
import pyarrow.parquet as pq

from analyst_agent.agent.tools import load_dataset
from analyst_agent.datasets import schema

SCHEMA = schema("demo", "gold")  # demo_gold, and nothing else
DEFAULT_OUT = Path(__file__).resolve().parents[3] / "data" / "demo_gold"


def download(url: str) -> bytes:
    # Pre-signed cloud-storage link: it carries its own short-lived permission, so no Databricks token is sent.
    with urllib.request.urlopen(url, timeout=120) as response:
        return response.read()


def fetch_table(w, warehouse_id: str, catalog: str, table: str,
                get: Callable[[str], bytes] = download) -> pa.Table:
    from databricks.sdk.service.sql import Disposition, Format, StatementState

    r = w.statement_execution.execute_statement(
        statement=f"SELECT * FROM {catalog}.{SCHEMA}.{table}", warehouse_id=warehouse_id,
        format=Format.ARROW_STREAM, disposition=Disposition.EXTERNAL_LINKS, wait_timeout="50s")
    deadline = time.monotonic() + 300
    while r.status.state in (StatementState.PENDING, StatementState.RUNNING):  # the warehouse may be waking up
        if time.monotonic() > deadline:
            raise TimeoutError(f"{table}: the warehouse took too long")
        time.sleep(5)
        r = w.statement_execution.get_statement(r.statement_id)
    if r.status.state != StatementState.SUCCEEDED:
        raise RuntimeError(f"{table}: query ended in state {r.status.state.value}")

    parts, chunk = [], r.result
    while chunk is not None:
        next_index = None
        for link in chunk.external_links or []:
            parts.append(pyarrow.ipc.open_stream(get(link.external_link)).read_all())
            next_index = link.next_chunk_index
        chunk = (w.statement_execution.get_statement_result_chunk_n(r.statement_id, next_index)
                 if next_index is not None else None)
    if not parts:
        raise RuntimeError(f"{table}: no rows; the demo run may not have built it yet")
    return pa.concat_tables(parts)


def export(w, warehouse_id: str, out: Path, catalog: str = "workspace",
           get: Callable[[str], bytes] = download) -> dict:
    """Write every gold table of the semantic layer as <out>/<table>.parquet, then export.json."""
    out.mkdir(parents=True, exist_ok=True)
    rows = {}
    for table in sorted(load_dataset("money")["tables"]):
        data = fetch_table(w, warehouse_id, catalog, table, get)
        pq.write_table(data, out / f"{table}.parquet")
        rows[table] = data.num_rows
    fact = pq.read_table(out / "fact_transaction.parquet", columns=["txn_date"])
    latest = max(d for d in fact.column("txn_date").to_pylist() if d is not None)
    manifest = {
        "source": f"{catalog}.{SCHEMA}",
        "exported_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "latest_txn_date": latest.isoformat(),
        "rows": rows,
    }
    (out / "export.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def main() -> None:
    from databricks.sdk import WorkspaceClient

    parser = argparse.ArgumentParser(description="Export the demo gold tables as Parquet.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    w = WorkspaceClient()
    warehouse_id = next(x.id for x in w.warehouses.list())
    manifest = export(w, warehouse_id, args.out)
    print(f"Exported {len(manifest['rows'])} tables from {manifest['source']}: "
          + ", ".join(f"{t} {n} rows" for t, n in manifest["rows"].items()))


if __name__ == "__main__":
    main()
