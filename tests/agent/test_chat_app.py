"""The chat page, run without a browser and with a fake agent. No network."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from analyst_agent.agent.loop import Answer

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[2] / "app" / "chat.py")


def ask_on_page(reply) -> AppTest:
    with patch("analyst_agent.agent.loop.ask", reply):
        return AppTest.from_file(APP, default_timeout=30).run().chat_input[0].set_value("How much?").run()


def test_answer_and_its_sql_appear_with_dollars_kept_literal():
    page = ask_on_page(lambda question, history: Answer(text="S$5 and S$6.", sql=["SELECT 1"], steps=2))
    assert not page.exception
    assert any(r"S\$5 and S\$6." == m.value for m in page.markdown)     # not read as a math formula
    assert page.code[0].value == "SELECT 1"


def test_follow_ups_get_the_earlier_turns():
    seen = []

    def reply(question, history):
        seen.append(history)
        return Answer(text=f"Answer to {question}", sql=[f"SELECT '{question}'"], steps=1)

    with patch("analyst_agent.agent.loop.ask", reply):
        page = AppTest.from_file(APP, default_timeout=30).run()
        page.chat_input[0].set_value("first").run()
        page.chat_input[0].set_value("and the second?").run()
    shown = [m.value for m in page.markdown if m.value in ("first", "Answer to first", "and the second?",
                                                           "Answer to and the second?")]
    assert shown == ["first", "Answer to first", "and the second?", "Answer to and the second?"]
    assert seen == [[], [{"question": "first", "text": "Answer to first", "sql": ["SELECT 'first'"]}]]


def test_new_chat_forgets_the_turns():
    with patch("analyst_agent.agent.loop.ask", lambda question, history: Answer(text="ok", steps=1)):
        page = AppTest.from_file(APP, default_timeout=30).run()
        page.chat_input[0].set_value("first").run()
        page.sidebar.button[0].click().run()
    assert page.session_state["turns"] == []


def test_an_example_question_can_be_clicked(monkeypatch):
    monkeypatch.setenv("ANALYST_BACKEND", "duckdb")
    asked = []
    with patch("analyst_agent.agent.loop.ask", lambda question, history: asked.append(question) or Answer(text="ok")):
        page = AppTest.from_file(APP, default_timeout=30).run()
        page.button(key="example-0").click().run()
    assert asked == ["How much did I spend in March 2026?"]


def test_demo_mode_says_synthetic_and_as_of(monkeypatch, tmp_path):
    (tmp_path / "export.json").write_text(json.dumps(
        {"latest_txn_date": "2026-11-29", "exported_at": "2026-12-16T15:57:56+00:00"}), encoding="utf-8")
    monkeypatch.setenv("ANALYST_BACKEND", "duckdb")
    monkeypatch.setenv("ANALYST_DUCKDB_DIR", str(tmp_path))
    page = AppTest.from_file(APP, default_timeout=30).run()
    note = page.info[0].value
    assert "Synthetic demo data" in note and "2026-11-29" in note


def test_failure_is_friendly_and_details_stay_off_the_public_page(monkeypatch):
    failed = lambda question, history: Answer(text="Sorry, I couldn't reach the language model just now.",  # noqa: E731
                                              error="ConnectionError: quota")
    page = ask_on_page(failed)                                           # real mode: details for me
    assert not page.exception and "couldn't reach" in page.warning[0].value
    assert any("quota" in c.value for c in page.caption)

    monkeypatch.setenv("ANALYST_BACKEND", "duckdb")                    # demo mode: no details
    page = ask_on_page(failed)
    assert not any("quota" in c.value for c in page.caption)


def test_a_crash_inside_ask_is_still_a_message(monkeypatch):
    def broken(question, history):
        raise RuntimeError("boom")
    page = ask_on_page(broken)
    assert not page.exception and "went wrong" in page.warning[0].value
