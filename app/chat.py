"""The chat page for the analyst agent. From the project folder:

  uv run streamlit run app/chat.py                                   # my real data (Databricks), this laptop only
  $env:ANALYST_BACKEND = "duckdb"; uv run streamlit run app/chat.py   # the synthetic demo (data/demo_gold)

Only the page lives here; the agent is `ask` in src. The mode comes from ANALYST_BACKEND, the same switch the
agent uses: `duckdb` is the demo on exported Parquet files, anything else is my real gold tables. With real
data it stays on this laptop (.streamlit/config.toml binds it to localhost).

Memory: the turns live in this browser tab only (st.session_state); the last few go back to the agent so
follow-ups work. Nothing is stored on the server, and a refresh or "New chat" forgets them.
"""

import json
import os
import time
from pathlib import Path

import pandas as pd
import streamlit as st

from analyst_agent import charts
from analyst_agent.agent import loop, tools
from analyst_agent.agent.duckdb_backend import DEFAULT_DIR

EXAMPLES = {
    "demo": [
        "How much did I spend in March 2026?",
        "Which month had the highest living spend?",
        "What share of my living spend goes to food?",
        "What are my top 5 food items by money spent?",
        "Do I spend more per day on weekends than on weekdays?",
        "How much did I spend in June 2026?",
    ],
    "real": [
        "How much did I spend last month?",
        "What's my average daily spending this term?",
        "What are my top 5 categories this year?",
    ],
}


def plain(text: str) -> str:
    """Streamlit reads $...$ as a math formula, which would garble "S$5 and S$6"."""
    return text.replace("$", r"\$")


def mode() -> str:
    return "demo" if tools.backend() == "duckdb" else "real"


def data_note() -> str:
    """Where the data comes from, in one line, for the top of the page."""
    if mode() == "real":
        return "Your real data: the gold tables in Databricks. This page runs on this laptop only."
    folder = Path(os.environ.get("ANALYST_DUCKDB_DIR") or DEFAULT_DIR)
    try:
        note = json.loads((folder / "export.json").read_text(encoding="utf-8"))
        as_of = f" Data up to {note['latest_txn_date']}, exported {note['exported_at'][:10]}."
    except (OSError, ValueError, KeyError):
        as_of = ""
    return ("**Synthetic demo data.** A made-up student's spending in Singapore, with the same habits and mess "
            "as a real expense sheet, cleaned by the same Databricks pipeline." + as_of)


def draw(chart: charts.Chart | None) -> None:
    """The chart picked from the result's shape (charts.py decides; this only draws)."""
    if chart is None:
        return
    if chart.kind == "metric":
        for column, value, slot in zip(chart.y, chart.rows[0], st.columns(len(chart.y))):
            slot.metric(charts.label(column), charts.show_number(column, value))
        return
    frame = pd.DataFrame(chart.rows, columns=chart.columns).rename(columns=charts.label)
    x, y = charts.label(chart.x), [charts.label(c) for c in chart.y]
    if chart.kind == "line":
        frame[x] = pd.to_datetime(frame[x])
        st.line_chart(frame, x=x, y=y)
    elif chart.kind == "column":
        # Every month is listed on the axis, so a month with no data stays as an empty, labelled slot
        # (st.bar_chart would drop it). One number per slot: the first number column.
        slots = frame[x].tolist()
        st.vega_lite_chart(frame, {
            "mark": {"type": "bar", "tooltip": True},
            "encoding": {
                "x": {"field": x, "type": "ordinal", "sort": None, "scale": {"domain": slots},
                      "axis": {"labelAngle": -45}},
                "y": {"field": y[0], "type": "quantitative"},
            },
        }, use_container_width=True)
        if frame[y[0]].isna().any():
            st.caption("An empty slot means no data that month (not S$0).")
    else:  # bars keep the query's order (a top-5 stays ranked), sideways so long item names fit
        st.bar_chart(frame, x=x, y=y, horizontal=True, sort=False)


def how_i_got_this(answer: loop.Answer, seconds: float) -> None:
    """Every query with its result table, and where the time went. Closed until clicked."""
    n = len(answer.queries)
    with st.expander(f"How I got this ({n} {'query' if n == 1 else 'queries'}, {seconds:.1f} s)"):
        for i, q in enumerate(answer.queries, 1):
            st.markdown(f"**Query {i}** · {q.seconds:.2f} s · {len(q.rows)} row{'s' if len(q.rows) != 1 else ''}"
                        + (" (first 200 shown)" if q.truncated else ""))
            st.code(q.sql, language="sql", wrap_lines=True)
            st.dataframe(pd.DataFrame(q.rows, columns=q.columns), hide_index=True)
        st.caption(f"{answer.steps} steps · model {answer.model_seconds:.1f} s · SQL {answer.sql_seconds:.2f} s. "
                   "The model writes the SQL and the explanation; every number comes from these results.")


def show(turn: dict) -> None:
    with st.chat_message("user"):
        st.markdown(plain(turn["question"]))
    with st.chat_message("assistant"):
        answer: loop.Answer = turn["answer"]
        if answer.error:
            st.warning(plain(answer.text))
            if mode() == "real":  # details only on my own laptop; the public page never shows them
                st.caption(f"Details: {answer.error}")
            return
        st.markdown(plain(answer.text))
        if answer.unsupported:
            st.warning(plain(f"⚠ {len(answer.unsupported)} number(s) in this answer weren't found in any query "
                             f"result: {', '.join(answer.unsupported)}. The model may have worked them out "
                             "itself; see How I got this."))
        draw(charts.chart_for(answer.queries))
        how_i_got_this(answer, turn["seconds"])


def history(turns: list[dict]) -> list[dict]:
    """What the agent gets back for follow-ups: question, answer text and SQL. No result rows."""
    return [{"question": t["question"], "text": t["answer"].text, "sql": t["answer"].sql}
            for t in turns if not t["answer"].error]


st.set_page_config(page_title="Analyst agent")
st.title("Ask about my spending")
st.info(data_note())

turns = st.session_state.setdefault("turns", [])
with st.sidebar:
    if st.button("New chat", use_container_width=True):
        turns.clear()
        st.rerun()
    st.caption(f"Follow-ups work: the last {loop.HISTORY_TURNS} questions are remembered in this tab only. "
               "Refreshing the page forgets them.")

for turn in turns:
    show(turn)

typed = st.chat_input("Ask a question about the spending data")  # drawn at the bottom wherever it's called
question = typed or st.session_state.pop("pending", None)

if not turns and not question:
    st.markdown("**Try one of these, or ask your own:**")
    columns = st.columns(2)
    for i, example in enumerate(EXAMPLES[mode()]):
        if columns[i % 2].button(example, key=f"example-{i}", use_container_width=True):
            st.session_state["pending"] = example
            st.rerun()

if question:
    with st.chat_message("user"):
        st.markdown(plain(question))
    with st.chat_message("assistant"), st.spinner("Thinking: reading the definitions and querying the data. "
                                                  "The first question can take up to a minute."):
        start = time.perf_counter()
        try:
            answer = loop.ask(question, history=history(turns))
        except Exception as e:  # noqa: BLE001 - ask() handles model and tool failures; this is the last guard
            answer = loop.Answer(text="Sorry, something went wrong answering that. Please try again.",
                                 error=loop.plain_error(e))
    turns.append({"question": question, "answer": answer, "seconds": time.perf_counter() - start})
    st.rerun()
