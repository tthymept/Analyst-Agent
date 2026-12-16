"""Prove a Databricks token can only ask the model (Phase 4 step 1). The public website will hold one,
so it must not be able to read a table, run SQL, open a Volume, or touch jobs, apps or tokens.

  $env:DEMO_MODEL_TOKEN = "<the scoped token>"      # PowerShell, this window only; never in a repo file
  uv run python -m analyst_agent.demo.check_token

Passes only if the model answers AND every other call is refused for lack of scope or permission.
Uses my normal login (~/.databrickscfg) only to look up the workspace URL and the warehouse id.
Prints pass or fail per check, never data. Run it again whenever the token is renewed.
"""

from __future__ import annotations

import os
import sys
from typing import Callable

from analyst_agent.agent.loop import DEFAULT_MODEL


def refused(error: Exception) -> bool:
    """A refusal because of the token's scope or permissions, not some other failure (a typo, a timeout)."""
    from databricks.sdk.errors import PermissionDenied, Unauthenticated
    text = str(error).lower()
    return isinstance(error, (PermissionDenied, Unauthenticated)) or "scope" in text or "permission" in text


def why(error: Exception) -> str:
    """Databricks' own error text, first line only: enough to debug, never data. The SDK appends
    "Config: host=..., account_id=..." to its errors; that part is cut, so the workspace URL never
    reaches a log (GitHub's are public)."""
    first_line = (str(error).strip().splitlines() or [""])[0].split(" Config:")[0]
    return f"{type(error).__name__}: {first_line[:200]}"


def run_checks(ask_model: Callable[[], object], forbidden: dict[str, Callable[[], object]],
               is_refusal: Callable[[Exception], bool] = refused) -> list[tuple[str, bool, str]]:
    """(check, passed, what happened) for the model call and each call that must be refused."""
    results = []
    try:
        ask_model()
        results.append(("ask the model", True, "answered"))
    except Exception as e:  # noqa: BLE001 - any failure here means the token is no use to the website
        results.append(("ask the model", False, f"failed: {why(e)}"))
    for name, call in forbidden.items():
        try:
            call()
            results.append((name, False, "ALLOWED"))
        except Exception as e:  # noqa: BLE001
            ok = is_refusal(e)
            results.append((name, ok, "refused" if ok else f"failed for another reason: {why(e)}"))
    return results


def main() -> None:
    from databricks.sdk import WorkspaceClient

    token = os.environ.get("DEMO_MODEL_TOKEN")
    if not token:
        sys.exit("Set DEMO_MODEL_TOKEN to the scoped token first (see the top of this file).")
    me = WorkspaceClient()  # my own login: only for the URL and the warehouse id
    warehouse_id = next(w.id for w in me.warehouses.list())
    w = WorkspaceClient(host=me.config.host, token=token, auth_type="pat")

    def ask_model():
        body = {"messages": [{"role": "user", "content": "Reply with the single word OK."}], "max_tokens": 10}
        reply = w.api_client.do("POST", f"/serving-endpoints/{DEFAULT_MODEL}/invocations", body=body)
        assert reply["choices"], "no answer"

    forbidden = {
        "run SQL on the warehouse": lambda: w.statement_execution.execute_statement(
            statement="SELECT 1", warehouse_id=warehouse_id, wait_timeout="10s"),
        "list SQL warehouses": lambda: list(w.warehouses.list()),
        "list the gold tables": lambda: list(w.tables.list(catalog_name="workspace", schema_name="gold")),
        "read the bronze Volume": lambda: list(w.files.list_directory_contents("/Volumes/workspace/bronze/raw")),
        "list jobs": lambda: list(w.jobs.list(limit=1)),
        "list apps": lambda: list(w.apps.list()),
        "list tokens": lambda: list(w.tokens.list()),
    }
    results = run_checks(ask_model, forbidden)
    for name, ok, what in results:
        print(f"{'pass' if ok else 'FAIL'}  {name:28} {what}")
    if not all(ok for _, ok, _ in results):
        sys.exit("The token is not safe for the public website (see FAIL above).")
    print("The token can ask the model and nothing else.")


if __name__ == "__main__":
    main()
