"""The agent's guardrails and loop, with no network: a scripted fake model and fake tools."""

import json

import pytest

from analyst_agent.agent import tools
from analyst_agent.agent.loop import ask

MONEY = tools.load_dataset("money")


def check(sql):
    return tools.check_sql(sql, MONEY)


# ---------------------------------------------------------------------------- semantic layer

def test_semantic_layer_lists_money():
    assert [d["name"] for d in tools.list_datasets()] == ["money"]
    assert "living_amount" in tools.describe_dataset("money")


def test_semantic_examples_pass_the_guardrails():
    for example in MONEY["examples"]:
        check(example["sql"])


# ---------------------------------------------------------------------------- SQL guardrails

@pytest.mark.parametrize("sql", [
    "SELECT living_spend FROM monthly_summary WHERE month = DATE'2026-03-01'",
    "SELECT * FROM workspace.gold.fact_transaction",
    "WITH t AS (SELECT term, SUM(living_spend) s FROM monthly_summary GROUP BY term) SELECT * FROM t",
    "SELECT d.date FROM dim_date d JOIN daily_living_spend s ON d.date = s.date",
])
def test_allowed_queries(sql):
    check(sql)


@pytest.mark.parametrize("sql, reason", [
    ("DROP TABLE monthly_summary", "Only SELECT"),
    ("DELETE FROM fact_transaction", "Only SELECT"),
    ("INSERT INTO dim_date SELECT * FROM dim_date", "Only SELECT"),
    ("SELECT 1; DROP TABLE dim_date", "exactly one"),
    ("SELECT * FROM workspace.silver.transactions", "not allowed"),
    ("SELECT * FROM workspace.bronze.sheet_rows", "not allowed"),
    ("SELECT * FROM system.billing.usage", "not allowed"),
    ("SELECT * FROM secrets", "Unknown table"),
    ("SELEC living_spend FROM", "Only SELECT|parse"),
])
def test_rejected_queries(sql, reason):
    with pytest.raises(tools.SqlRejected, match=reason):
        check(sql)


def test_limit_added_only_when_missing():
    assert "LIMIT 200" in check("SELECT * FROM fact_transaction")
    assert "LIMIT 5" in check("SELECT * FROM fact_transaction LIMIT 5")


def test_rejected_query_never_reaches_databricks():
    result = tools.run_sql("DROP TABLE monthly_summary")       # would fail on _client() if it got that far
    assert "error" in result and "Only SELECT" in result["error"]


# ---------------------------------------------------------------------------- loop

def tool_call(i, tool, **args):
    return {"id": f"call_{i}", "type": "function", "function": {"name": tool, "arguments": json.dumps(args)}}


def scripted(*replies):
    """A fake model that returns the given assistant messages in order and records what it was sent."""
    sent = []

    def chat(messages, specs):
        sent.append([dict(m) for m in messages])
        return replies[len(sent) - 1]
    chat.sent = sent
    return chat


def fake_tools(name, args):
    if name == "describe_dataset":
        return "tables: monthly_summary"
    if name == "run_sql" and "bad" in args["sql"]:
        return {"sql": args["sql"], "error": "UNRESOLVED_COLUMN"}
    return {"sql": args["sql"], "columns": ["living_spend"], "rows": [["720.81"]], "truncated": False}


def test_loop_runs_tools_and_returns_answer():
    chat = scripted(
        {"content": "", "tool_calls": [tool_call(1, "describe_dataset", name="money")]},
        {"content": "", "tool_calls": [tool_call(2, "run_sql", sql="SELECT bad FROM monthly_summary")]},
        {"content": "", "tool_calls": [tool_call(3, "run_sql", sql="SELECT living_spend FROM monthly_summary")]},
        {"content": "You spent S$720.81 in March 2026."},
    )
    answer = ask("How much did I spend in March 2026?", chat=chat, run_tool=fake_tools)

    assert answer.text == "You spent S$720.81 in March 2026."
    assert answer.sql == ["SELECT living_spend FROM monthly_summary"]      # the failed query isn't reported
    assert answer.steps == 4
    last = chat.sent[-1]
    assert last[-1]["role"] == "tool" and "720.81" in last[-1]["content"]  # results go back to the model
    assert any("UNRESOLVED_COLUMN" in m["content"] for m in last if m["role"] == "tool")


def test_answer_carries_results_timings_and_the_number_check():
    chat = scripted(
        {"content": "", "tool_calls": [tool_call(1, "run_sql", sql="SELECT living_spend FROM monthly_summary")]},
        {"content": "You spent S$720.81, about S$24.03 a day."},          # 24.03 was never queried
    )
    answer = ask("How much did I spend in March 2026?", chat=chat, run_tool=fake_tools)

    assert [(q.sql, q.columns, q.rows) for q in answer.queries] == [
        ("SELECT living_spend FROM monthly_summary", ["living_spend"], [["720.81"]])]
    assert answer.unsupported == ["24.03"]
    assert answer.model_seconds >= 0 and answer.sql_seconds >= 0 and answer.error is None


def test_follow_up_sees_earlier_turns_and_their_sql():
    chat = scripted({"content": "April was S$650.00, against S$720.81 in March."})
    history = [{"question": f"q{i}", "text": f"a{i}", "sql": [f"SELECT {i}"]} for i in range(5)]
    history[-1] = {"question": "How much in March?", "text": "S$720.81 in March.",
                   "sql": ["SELECT living_spend FROM monthly_summary"]}
    answer = ask("and in April?", chat=chat, run_tool=fake_tools, history=history)

    sent = chat.sent[0]
    users = [m["content"] for m in sent if m["role"] == "user"]
    assert users == ["q2", "q3", "How much in March?", "and in April?"]     # only the last 3 turns, then the new one
    assert "SELECT living_spend FROM monthly_summary" in sent[-2]["content"]  # the earlier SQL comes along
    assert answer.unsupported == ["650.00"]   # 720.81 was said before, so it's backed; 650.00 was never queried


def test_model_failure_is_a_plain_answer_not_a_crash():
    def broken(messages, specs):
        raise ConnectionError("Too many requests. Config: host=https://dbc-example.cloud.databricks.com")
    answer = ask("How much?", chat=broken, run_tool=fake_tools)
    assert "couldn't reach the language model" in answer.text
    assert answer.error.startswith("ConnectionError: Too many requests") and "dbc-" not in answer.error


def test_tool_crash_goes_back_to_the_model():
    def crashing(name, args):
        raise TimeoutError("warehouse unreachable")
    chat = scripted(
        {"content": "", "tool_calls": [tool_call(1, "run_sql", sql="SELECT 1")]},
        {"content": "The data isn't reachable right now."},
    )
    answer = ask("How much?", chat=chat, run_tool=crashing)
    assert answer.text == "The data isn't reachable right now." and answer.queries == []
    assert "warehouse unreachable" in chat.sent[-1][-1]["content"]


def test_loop_asks_again_after_an_empty_reply():
    chat = scripted(
        {"content": "", "tool_calls": [tool_call(1, "run_sql", sql="SELECT living_spend FROM monthly_summary")]},
        {"content": ""},                                                     # the model stops without answering
        {"content": "You spent S$720.81."},
    )
    answer = ask("How much?", chat=chat, run_tool=fake_tools)
    assert answer.text == "You spent S$720.81."
    assert chat.sent[-1][-1]["role"] == "user" and "answer" in chat.sent[-1][-1]["content"]


def test_loop_stops_at_step_limit():
    looping = scripted(*[{"content": "", "tool_calls": [tool_call(i, "list_datasets")]} for i in range(20)])
    answer = ask("anything", chat=looping, run_tool=lambda name, args: [])
    assert "step limit" in answer.text
