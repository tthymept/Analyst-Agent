# Phase 4: public demo

Status (17 Dec 2026): steps 1, 2, 7a, 3, 4a and 4b done. Databricks Apps are available on Free Edition (up to 3, each stops after 24 h), and a token with only `model-serving-inference` at Full access can ask the model and was refused on all 7 other checks. The agent can now run its SQL on DuckDB over Parquet with the same guardrails; 57 reference queries give the same results as on Spark. The demo tables are exported as Parquet (`uv run export-demo`) and the agent answers from them with no SQL warehouse. Answers now carry their query results and timings, and numbers no result backs up are flagged (it caught the model subtracting on its own). The app has demo and real modes, example questions and follow-ups; tried in Chrome on the demo data. The first answer of a chat takes about a minute (model side), to fix before going public. Answers now get a chart picked from the result's shape (months with no data are empty slots, never bridged), a "How I got this" section and the ⚠ badge. Next: 4c, usage limits and the slow first answer. Full details: `phase-4-build-log.md` in this folder.

## What Phase 4 builds

Anyone can open a link, ask a question in plain English, and see the answer, the SQL behind it and a chart, on synthetic data. I can do the same on my real data, behind my own login. A recruiter can see what it does and how it would help a company.

```
public (anyone)                                   private (me)
Streamlit Community Cloud                         Databricks App, behind my Databricks login
  app/ with ANALYST_BACKEND=duckdb                  app/ with ANALYST_BACKEND=databricks
  demo_gold exported as Parquet (step 7)            gold, read-only identity (step 8)
  model: token scoped to model-serving-inference    model: the app's own identity
```

Done when (from the plan): **a stranger opens the link on a phone, asks 3 questions and sees answers with SQL and charts; I can ask the same on my real data through the private app; and no real data, token or workspace URL is reachable from the public site or the repo.**

## Steps

Built one step at a time: Claude builds and explains, I test, then say "next".

1. Access check: can Free Edition run Databricks Apps (how many, does it stop by itself)? Can a token be limited to the model? `demo/check_token.py` proves a token reaches the model and nothing else. **Done.**
   - 1a. Findings and the token check script. **Done.**
   - 1b. Four 1-day test tokens: Read-level scopes can't send the POST that asks a model; `model-serving-inference` at Full access alone passes all 8 checks. Errors now show the reason, never the workspace URL (5 tests). **Done.**
2. Backend switch: `ANALYST_BACKEND=databricks|duckdb`; DuckDB on Parquet, each query translated with `sqlglot` after the same guardrails, file access off after loading. 57 golden and example queries match Spark (60 tests). **Done.**
3. Fuller agent result: rows, timings, errors in `Answer`; a check that every number in the answer comes from a query result (`grounding.py`). 11 new tests; on demo data it flagged a difference the model computed itself. **Done.**
4. The app: chat, example questions, a chart from the result's shape, "How I got this", "synthetic data" and "data as of" labels, usage limits.
   - 4a. Demo/real modes with a label and as-of date, example questions, follow-ups (last 3 turns with their SQL), New chat, friendly errors. 8 tests; tried in Chrome. **Done.**
   - 4b. A chart chosen from the result's shape (`charts.py`); "How I got this" (SQL, result table, timings); the ⚠ badge. Months with no data are empty labelled slots. 15 tests; tried in Chrome. **Done.**
   - 4c. Usage limits per visitor and per day; the slow first answer.
5. Dashboard page in the app.
6. "For companies" page.
7. Export `demo_gold` as Parquet (moved ahead of step 3, 16 Dec):
   - 7a. `uv run export-demo`: 4 typed Parquet files and an as-of note in `data/demo_gold/`; demo_gold fixed in code. Run for real; the agent answered from it via DuckDB. **Done.**
   - 7b. The nightly run publishes the files for the public website (with step 9).
8. Private app: a Databricks App on real `gold`, its own read-only identity.
9. Public website on Streamlit Community Cloud, plus a CI check with a fake model.
10. README and demo GIF.

## Decisions

- **Fake data goes through Databricks** (15 Dec): the same pipeline as the real data (Phase 3 step 11).
- **One app, two ways in** (15 Dec): a public website on demo data, a private app on real data.
- **No outside LLM** (15 Dec): both use the Databricks-hosted model.
- **The public site never reaches the workspace's data** (15 Dec): it reads exported Parquet; its only Databricks credential is a token with only `model-serving-inference` at Full access (16 Dec), checked by `demo/check_token.py`.

## Things to check during Phase 4

- **Apps stop after 24 h on Free Edition:** fine for a private app I start when I need it; not verified how long a start takes.
- **The app's read-only identity:** whether an app's service principal can be given SELECT on `gold` only. Step 8.
- **Model allowance under public use:** not measured; the site's daily limit starts low.
- **Slow answers (16–17 Dec):** 9 to 83 s for a new chat's first question, 3 s for a follow-up; "How I got this" showed model 69.8 s vs SQL 0.40 s, so it's the model. Cause not found yet (4c).
- **My main Databricks token expires 17 Jan 2027:** renew it in both places (`~/.databrickscfg` and the GitHub secret) before then.

## New ideas you'll meet

- **Token scopes / least privilege:** a credential that can do only the one thing it's for.
- **Databricks Apps** and their **service principal** (an app's own identity).
- **Backend switch, DuckDB, Parquet, SQL transpiling** (`sqlglot`).
- **Hosting:** Streamlit Community Cloud, app secrets, rate limits.
