# Phase 3: agent v1

Status (15 Dec 2026): steps 0–8, 9a–9d and 10 done. On 6 Nov, agent **53/55**, Genie with the semantic layer (round B) **52/55**, Genie with tables only (round A) **31/55**. The agent passes the gate by one question, which is effectively a tie; decided 15 Dec to record it as a tie in step 12. Next: step 11, now a fake sheet through the real pipeline (decided 15 Dec, so the public demo in Phase 4 can use it). Databricks refused all compute from 6 Nov to 12 Dec, which paused the work; it's back. Full details of every step: `phase-3-build-log.md` in this folder.

## What Phase 3 builds

An analyst agent: I ask a question in plain English, it writes SQL against gold, the warehouse computes the answer, and it explains the result with what it includes or leaves out.

```
"How much did I spend in March?"
  │
loop.py ──► model (Databricks-hosted) ── "call describe_dataset('money')"
  │            ▲            │
  │            │            └─ "call run_sql('SELECT ... FROM monthly_summary ...')"
  │            │                       │
  │      tool results         tools.py: check_sql (one SELECT, gold only, LIMIT) → warehouse
  ▼
"S$… in March 2026 (excludes tuition and hall fees)."
```

- **Semantic layer** (`semantic/money.yml`): what every gold table, column and metric means, the rules, and example SQL.
- **Tools** (`agent/tools.py`): `list_datasets`, `describe_dataset`, `run_sql`, with SQL guardrails.
- **Loop** (`agent/loop.py`): hand-written tool calling, the model behind one `chat` function.
- **Evals:** a golden question set and a scorer, compared with Databricks Genie.

Done when (from the plan): **the agent beats Genie on the golden question set.**

## Steps

Built one step at a time from step 6 on: Claude builds and explains, I test, then say "next".

0. Housekeeping: `CLAUDE.md` (rules and pace), docs in `uni-copilot`'s format (`docs/`). **Done.**
1. `semantic/money.yml`: the 4 gold tables, their columns, the rules ("spending" = living spend; no data ≠ S$0; per-day divides by tracked days), metric definitions and 4 example question → SQL pairs. **Done.**
2. `src/analyst_agent/agent/tools.py`: `list_datasets`, `describe_dataset`, `run_sql`; `check_sql` parses the SQL with `sqlglot`: one statement, `SELECT` only, gold tables only, `LIMIT 200` added, 30 s timeout. **Done.**
3. `src/analyst_agent/agent/loop.py` + `cli.py`: the tool-calling loop (max 8 steps), tool errors returned to the model, `uv run ask "..." [--sql] [--model ...]`. **Done.**
4. `tests/agent/test_agent.py`: guardrail tests (allowed and rejected queries) and loop tests with a scripted fake model, no network. **Done.**
5. Model comparison on real data: 5 hosted models, 4 questions, answers checked by hand. Default: Qwen 3.5 122B. **Done.**
6. `evals/golden.yml`: 55 questions in 7 groups (months, terms, categories, items, time patterns, money in, traps), each with a reference SQL query and a type (`value`, `no_data`, `refuse`). Answers are computed from the reference SQL, never stored in the repo; a private, git-ignored copy (`evals/golden-answers.private.md`) is for checking by hand. Checked by recomputing every answer from silver with separate SQL: 53/53 match. **Done.**
7. `src/analyst_agent/agent/evals.py` + `uv run eval`: runs every reference query and the agent, scores each answer (`value`: every expected number, label and date present; `no_data`: says so, never S$0; `refuse`: declines), prints pass/fail and a summary by level, saves the full report to `evals/runs/*.private.json` (git-ignored). 12 scoring tests. Baseline: **47/55**. **Done.**
8. Fix the agent from the eval failures, re-run the eval, keep only changes that raise the score. Only general rules, never answers for a specific golden question (overfitting).
   - 8a. Prompt: numbers only from SQL, answer the question as asked, describe the method truthfully, decline instead of substituting data. Scorer tightened (answer must be in the lead; refuse = no query) and `--rescore` added. 47 → **50/55**. **Done.**
   - 8b. Semantic layer: example questions replaced (they leaked golden questions), rules for category vs item, one-offs and money direction, per-month averages, a month without a year, lower-case item matching; the loop asks again after an empty reply; scorer accepts "no data (not S$0)". **53/55** in two full runs. **Done.**
9. Genie baseline: a Genie space on the same gold tables, the same questions, the same scoring. **The gate: the agent must beat Genie with our rules and examples (round B).**
   - 9a. Access check: the Genie API works on Free Edition. **Done.**
   - 9b. Create the space from code, ask one test question. **Done.**
   - 9c. Run and score round A (tables only): **31/55**, every wrong answer from a wrong query. **Done.**
   - 9d. Round B and the agent on the same day: **52/55 vs 53/55**, effectively a tie. **Done; how to settle it is open.**
10. Simple chat UI: a Streamlit page in `app/chat.py`, on this laptop only for now. **Done.**
11. Synthetic dataset for public demos, through the real pipeline (decided 15 Dec):
   - 11a. A generator for a fake workbook (`demo/fake_sheet.py`): a tab per month, the real sheet's quirks (schema drift, date only on a day's first row, swapped dates, summary rows, opening balances, one-offs, reimbursable items, a month with no data), the real spending rhythm from counts and shares, made-up items, names and numbers. 6 tests run it through the real silver and gold code. **Done.**
   - 11b. A fake Google Sheet filled from it (`demo/write_sheet.py`): typed cells (text dates stay text, formulas stay formulas), an About tab first (made-up data, what it's for, how to read it), every tab rebuilt in one batch, writes only to a sheet titled "Demo…" and never to the real sheet's id, then reads it back the way the ingest does and compares every cell. 6 tests, no network. The sheet exists, is shared with the service account as Editor, and was filled on 16 Dec (17 tabs). **Done.**
   - 11c. The same ingest and job load it into `demo_bronze` / `demo_silver` / `demo_gold`, separate schemas next to the real ones (the job runs a second time with a `dataset` parameter). The silver data tests, balance check and gold tests must pass on it.
     - 11c-1. `row_rules` switch in `silver_transactions.py`: the rules listed by tab and row in `rules.py` belong to the real sheet; the demo turns them off. Default on, so the real path is unchanged. Tests use it instead of a monkeypatch; one more test shows the real rules would misfire on the demo. **Done.**
     - 11c-2. Notebooks and job: a `dataset` job parameter (`real` by default / `demo`) picks the schemas and the switch, through `src/analyst_agent/datasets.py`. 5 tests; bundle validates. **Done** (the notebooks are first checked by the nightly run after the push).
     - 11c-3. `pull_sheet.py --dataset demo`: reads `DEMO_SHEET_ID`, uploads to the `demo_bronze` Volume. Without the option, nothing changes. 3 tests. **Done.**
     - 11c-4. Create the demo schemas and Volume once (`setup/02_create_demo_schemas.sql`), add the `DEMO_SHEET_ID` GitHub secret, and the nightly workflow runs the demo after the real data.
     - 11c-5. First demo run (asks first) and checks.
12. Final check and wrap-up: record the Genie gate as a tie (53 vs 52), the main finding (the semantic layer raised Genie from 31 to 52), and the open items that move to Phase 4 and later.

Commit status: steps 1–5 in `602447a`. Step 0 (docs) is in the next commit.

## Decisions

- **Model:** a free model hosted by Databricks, so data stays in Databricks. Qwen 3.5 122B by default; any endpoint with `--model`. Claude or Gemini later, behind the same `chat` function, with names replaced by tokens first.
- **The model never does arithmetic:** every number comes from `run_sql`.
- **Guardrails in code, not in the prompt:** `check_sql` rejects anything but one `SELECT` on gold before it reaches Databricks.
- **Tool errors go back to the model,** not to me, so it can fix its own query.
- **Written by hand first,** before LangGraph or Agent Bricks, to understand what those frameworks do.
- **Golden answers are computed, not stored** (step 6): the repo keeps each question's reference SQL; the expected answer is whatever it returns from gold at eval time. No real numbers in the public repo, and answers stay right as the data grows. A private copy (`*.private.*`, git-ignored) is for checking by hand.
- **The Genie gate is a tie** (15 Dec): 53 vs 52 of 55 is within the noise. What it shows is that the semantic layer does most of the work.
- **Fake data goes through the real pipeline** (step 11, 15 Dec): a fake sheet, not fake gold tables, so the demo proves the ingest, the data tests and the living-spend rule on data anyone can see.

## Things to check during Phase 3

- **Agent identity:** `run_sql` runs with my own Databricks login. A read-only identity scoped to gold would be stronger. Not verified whether Free Edition supports one.
- **Genie on Free Edition:** whether a Genie space can be created and queried in a way we can score.
- **Answer stability:** with `temperature = 0` the same question should give the same SQL; not yet measured over many runs.
- **Names in item text:** the model sees item names (some contain friends' names) inside Databricks. Fine for a Databricks-hosted model; must be tokenised before any outside model.

## New ideas you'll meet

- **Tool calling / function calling:** the model asks for a function, your code runs it.
- **Agent loop (ReAct):** think → act (tool) → observe → repeat → answer.
- **Text-to-SQL** and the **semantic layer**.
- **Guardrails** and **SQL parsing** (an abstract syntax tree).
- **Fake / scripted model** for tests.
- **Evals, golden set, execution accuracy, baseline.**
