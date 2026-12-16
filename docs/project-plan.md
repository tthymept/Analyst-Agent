# analyst-agent: project plan

A personal data platform that turns my money tracker (a Google Sheet) into clean, tested tables in Databricks, a dashboard, and an LLM analyst agent that answers questions about my spending in plain English. It's built to learn data engineering (pipelines, data quality, dimensional modelling) and AI engineering (tool calling, text-to-SQL, guardrails, evals) on real, messy data.

Status as of 16 Dec 2026: **Phase 0 (setup) done** (19 Oct): Databricks Free Edition, GitHub repo, Google service account, nightly ingest into bronze; details `docs/phase-0/`. **Phase 1 (pipeline) done** (30 Oct): `silver.transactions` cleaned in PySpark with data tests, and the balance check (`silver.balance_check`) shows every month's recomputed balance matches the sheet or differs only by a known sheet formula error; details `docs/phase-1/`. **Phase 2 (gold + dashboard) done** (30 Oct): 4 gold tables, monthly living spend reconciles with the sheet's own totals, AI/BI dashboard deployed by the bundle; the dashboard's visual review is still open; details `docs/phase-2/`. **Phase 3 (agent v1) done** (16 Dec): semantic layer, guarded tools, hand-written loop, a 55-question golden set with an eval runner, a Genie baseline, a local chat page, and a synthetic demo sheet that goes through the same pipeline nightly into `demo_*` schemas. The gate ended in a tie: agent 53/55, Genie with the semantic layer 52/55 (31/55 without it); details `docs/phase-3/`. **Next: Phase 4, a public demo** (decided 15 Dec, section 9): a fake sheet through the same Databricks pipeline, a public website on that demo data, and a private app on my real data. Databricks refused all compute from 6 Nov to 12 Dec (cause unknown, Appendix A); the pipeline caught up on 12 Dec. A visitor's overview is in `README.md`.

"Verified" below means checked on my own data or workspace; "Not verified" means designed but not yet tested. Real amounts and names never appear in this repo (see section 8).

---

## 1. Goals and non-goals

**Goals**

- Ask questions about my money in plain English ("how much did I spend on food this term?") and get answers I can trust, with the SQL behind them.
- A pipeline that fixes the sheet's real data-quality problems in code, with tests, instead of by hand in formulas.
- One definition of "living spend", used everywhere: dashboard, agent, and any later dataset.
- An agent that is dataset-agnostic: the money tracker is the first dataset, not the only one.
- Everything free: Databricks Free Edition, GitHub Actions on a public repo, the Google Sheets API, Databricks-hosted models, Streamlit Community Cloud.
- Learn by building: each phase ends with something working and a write-up of what I learned.
- Reachable: anyone with a link can try the agent and the dashboard on synthetic data, see the SQL behind each answer, and read how the same approach would help a company. I can reach my real data the same way, behind a login only I have.

**Non-goals**

- Replacing the sheet. The sheet stays my input app.
- Budgeting advice, investment advice, or anything that moves money.
- Publishing my real data. Anything public uses a synthetic dataset.
- Letting the public use my Databricks workspace. Visitors never reach my SQL warehouse, my tables or my jobs; the only Databricks service they use is the model, through a token that can do nothing else.
- Real-time updates. Once a day is enough for how often I log.

## 2. Architecture at a glance

The sheet stays the input. Once a day a GitHub Action pulls it and pushes a raw snapshot into Databricks. Everything after that runs inside Databricks, and the dashboard and the agent read only from gold.

```
Google Sheet ──► GitHub Actions ──push raw snapshot──► Databricks Free Edition
(I type here)    (nightly cron, Sheets API, read-only)
                                     ┌──────────────────────────────────────────────────┐
                                     │ Volume ──► Bronze ──► Silver ──► Gold             │
                                     │ (JSON)     (append)   (rebuild,   (rebuild,       │
                                     │                        tests)     tests)          │
                                     │                                    │      │       │
                                     │                      read-only SQL │   AI/BI      │
                                     │                                    ▼   dashboard  │
                                     │          LLM endpoint ◄──► Analyst agent ◄──► me  │
                                     └──────────────────────────────────────────────────┘
```

| Component | What it does | Where |
| --- | --- | --- |
| Google Sheet | My money tracker, one tab per month, updated every 1–5 days | Google Drive |
| Ingest | Reads every tab three ways (values, formatted, formulas) and uploads a JSON snapshot | `src/analyst_agent/ingest/`, GitHub Actions |
| Bronze | Every snapshot, unchanged, one row per sheet row | `workspace.bronze.sheet_rows` |
| Silver | One clean row per money movement, plus the balance check | `workspace.silver.*` |
| Gold | Facts, dates and metrics; the only layer anything downstream reads | `workspace.gold.*` |
| Dashboard | Databricks AI/BI dashboard on gold | `databricks/dashboards/`, deployed by the bundle |
| Analyst agent | Tool-calling loop: semantic layer → SQL → answer | `src/analyst_agent/agent/`, my laptop |
| LLM | A model hosted by Databricks, so data stays in Databricks | Databricks Foundation Model API |
| Demo sheet (Phase 3) | A fake Google Sheet with the real sheet's quirks, made-up numbers and names | Google Drive, public |
| Demo pipeline (Phase 3) | The same ingest and job on the demo sheet | `workspace.demo_bronze` / `demo_silver` / `demo_gold` |
| Public website (Phase 4) | Chat, dashboard and a "for companies" page on demo gold, open to anyone | Streamlit Community Cloud |
| Private app (Phase 4) | The same app on my real gold tables, behind my Databricks login | Databricks Apps, inside my workspace |

**From Phase 4: two ways in.** One app (`app/`), with the data source chosen by a setting. The public website never has access to real data.

```
 Demo sheet ──► same ingest + job ──► demo_gold ──export Parquet──► PUBLIC website (Streamlit Community Cloud)
 (fake)                                                              anyone with the link
                                                                     SQL: DuckDB on the Parquet files
                                                                     model: Databricks, token scoped to model serving only

 My sheet ───► same ingest + job ──► gold ───────────────────────► PRIVATE app (Databricks App)
 (real)                                                              login = my Databricks login
                                                                     SQL: the SQL warehouse, gold only
                                                                     data never leaves Databricks
```

**Push, don't pull:** Free Edition limits outbound internet, so a notebook calling the Google API may be blocked. The GitHub Action authenticates with a Google service account (Viewer on the sheet) and uploads through the Databricks Files API.

## 3. Upstream: the sheet

One tab per month (`8/25` … `10/26`), plus 2 template tabs. About 1,300 transactions so far. Coverage has gaps on purpose: I only log while I'm in Singapore, so there's no June or December tab, and July starts late.

Every problem below is a standard data-engineering problem, fixed in the pipeline rather than by hand.

| # | Issue | Example | Fix in the pipeline |
| --- | --- | --- | --- |
| 1 | One tab per month | `1026`, `926` … `825` | Read every month tab; derive the month from the tab name; skip templates |
| 2 | Schema drift | `Payment Method` disappears from Mar 2026; the first tab has no `Remaining` column and a different income header | Find columns by header name, not position; a missing column becomes null |
| 3 | Date only on the first row of each day | Several rows share one date | Fill each date down to the rows below it |
| 4 | Day/month swapped, or dates as text | 6 Jan read as 1 Jun; `13/1` stored as text | Try the date as stored and swapped; keep the one inside the tab's month |
| 5 | Summary rows mixed in with data | `Total`, `Avg`, `Normal` rows | Drop rows with no item and no category |
| 6 | Formulas as values | `=a+b` in an income cell | Read the computed value |
| 7 | Balance carried over typed as income | `Start`, `Monthly Start` at the top of a tab | `txn_kind = 'opening_balance'` for the tab's first money-in row |
| 8 | Hard-coded FX rates | The THB rate differs between months and columns | THB columns not read; a real rate table later |
| 9 | Wrong categories | A breakfast filed under Travel | Majority vote per item, plus explicit overrides |
| 10 | Inconsistent item names | `air con` / `Air-Con` / trailing spaces | `item_clean`: lower case, single spaces |
| 11 | Exclusions hidden in formulas | `=SUM(E2:E147)-E110-E74` | Explicit flags (`is_one_off`, `is_reimbursable`), not formulas |
| 12 | Big one-offs swamp the totals | Tuition and hall fees | Living spend leaves them out by definition |
| 13 | Derived columns stored as data | `Remaining`, `Daily Expense` | Not used as data; the balance check recomputes and compares |

## 4. Core component A: the pipeline

A Databricks job, `sheet_pipeline`, with three tasks in order. Started by the nightly ingest workflow.

### 4.1 Bronze: `bronze.sheet_rows` (append-only)

- One row per sheet row per snapshot, cells kept as JSON strings exactly as fetched (raw value, formatted text, formula).
- Snapshots already loaded are skipped, so re-running is safe.
- Bronze only grows: it keeps every night's copy, so I can see what the sheet looked like on any day.

### 4.2 Silver: `silver.transactions` and `silver.balance_check` (full rebuild)

- Rebuilt every night from the newest snapshot, in PySpark (`transform/silver_transactions.py`). The rules it uses live in `transform/rules.py`.
- One row per money movement. A sheet row with both money in and money out (a split bill) becomes two rows.
- **`txn_kind`:** `expense`, `opening_balance`, `funding` (family money: allowance, tuition and hall money), `income` (interest, cashback, small gifts), `refund` (paid back: by a friend, or for work), `adjustment` (`Correction` rows that fixed the sheet's balance).
- **Flags:** `is_one_off` (tuition, hall), `is_reimbursable` (work money paid and paid back), `excluded_in_sheet` (what the sheet's formulas subtracted, for comparison only), `study_year`, `semester`, `term`.
- **Data tests** run before every write. A missing or out-of-month date, an amount ≤ 0 or a duplicate ID fails the job and keeps the previous table.
- **Balance check** (the Phase 1 gate): each tab's closing balance is recomputed from the transactions and compared with the sheet's `Remaining`. Known gaps are sheet formula errors, each listed with its reason in `rules.KNOWN_BALANCE_DRIFT`; a new gap is a warning.

### 4.3 Gold (full rebuild)

| Table | One row per | Holds |
| --- | --- | --- |
| `fact_transaction` | money movement | Silver + `month`, `is_living_spend`, `is_payback`, `living_amount` |
| `dim_date` | day, 1 Jul 2025 – 31 May 2029 | study year, semester, term, weekday, `is_tracked` |
| `daily_living_spend` | tracked day | living spend, S$0 on days with no purchases |
| `monthly_summary` | month with tracked days | living spend and its daily average, one-offs, work money, funding, income |

**Living spend** (defined once, in `transform/gold.py`) = my own share of everyday spending: expenses that aren't one-offs or reimbursable, minus what friends paid back. Corrections are their own `txn_kind`, so they're already out. Cashback and small gifts are income and don't reduce it.

**`is_tracked`:** a day I was in Singapore and logging. It tells "spent S$0" apart from "no data".

## 5. Core component B: the dashboard

A Databricks **AI/BI dashboard**, "Money in Singapore", defined as code in `databricks/dashboards/money.lvdash.json` and deployed by the bundle on every push. It reads only from gold: headline numbers, monthly trend by term, purchases by category, per-day spend by term, daily spend, and a money map (Sankey: spend type → category). Edits made in the Databricks UI are pulled back into the repo with `databricks bundle generate dashboard`.

## 6. Core component C: the analyst agent

The agent writes SQL and lets the warehouse do the maths. The LLM's job is to understand the question, write and fix the query, and explain the result.

### 6.1 Tools

| Tool | Status | What it does |
| --- | --- | --- |
| `list_datasets` | Built | The catalogue, one line per dataset |
| `describe_dataset(name)` | Built | The semantic layer: tables, columns, rules, metrics, example SQL |
| `run_sql(sql)` | Built | One guarded `SELECT` on the dataset's tables; returns rows or an error to fix |
| `search_values(column, text)` | Phase 4 | Fuzzy or vector lookup of real values ("public transport" → bus and MRT items) |
| `make_chart(spec)` | Replaced in Phase 4 | The app picks a chart from the result's shape (a date or category column plus a number), not from the question, so the model needn't do it |

### 6.2 Semantic layer

`semantic/money.yml`, one file per dataset: every gold table and column in words, the rules ("spending" means living spend; no data is not S$0; per-day averages divide by tracked days), metric definitions in SQL, and example question → SQL pairs. Without it, an LLM happily adds up tuition and opening balances. When the agent gets a meaning wrong, this file is the first place to fix.

### 6.3 Guardrails

Checked in code (`agent/tools.py`) by parsing the SQL with `sqlglot` before it reaches Databricks:

- exactly one statement, `SELECT` only (no `INSERT`, `UPDATE`, `DELETE`, `CREATE`, `DROP`, `SET`, even nested);
- only the dataset's own gold tables;
- `LIMIT 200` added when missing; 30 s timeout;
- a rejected query goes back to the model as an error, so it can fix it.

Not built yet: a separate read-only identity for the agent (see section 11).

### 6.4 Where RAG fits (and where it doesn't)

| Use | Worth it? | Why |
| --- | --- | --- |
| Embedding transaction rows to answer "how much did I spend" | No | Retrieval returns the top few rows, not all of them, so totals come out wrong. Aggregations belong in SQL |
| Fuzzy matching of item names | Yes | Hundreds of free-text item names with many spellings |
| Few-shot examples (the most similar verified question → SQL pairs) | Yes | The standard way to raise text-to-SQL accuracy |
| Routing across datasets | Once there are 3+ datasets | Keeps the prompt small |
| Free-text notes | Yes | Unstructured text is what RAG is for |

### 6.5 Evals

- A **golden question set**: 40–60 questions with answers computed by hand in SQL. Easy, multi-step, ambiguous and trick questions ("how much did I spend in June?" must answer "no data", not S$0).
- Measured: answer accuracy, tool calls, latency. Re-run after every prompt, model or semantic-layer change.
- **Baseline: Databricks Genie** on the same gold tables. The Phase 3 gate is beating it.

### 6.6 LLM

Behind one `chat` function, so swapping providers is one new function. Default: a model hosted by Databricks (Qwen 3.5 122B), so data stays in Databricks. A third-party model (Claude, Gemini) is a later option, with people's names replaced by tokens first. The loop is written by hand before reaching for a framework, to understand what frameworks do.

From Phase 4 the public website uses the same Databricks-hosted model (decided 15 Dec: no outside API), so the demo shows the same agent the evals measured. Its token is scoped to model serving only. Visitors' questions count against my Free Edition model allowance, so the site has per-visitor and per-day limits (section 8).

## 7. How everything connects

### 7.1 Repo layout

See `README.md` → Repo layout. Rule of thumb: **logic lives in `src/`, notebooks only read → call → write**, so the logic is tested on a laptop.

### 7.2 Wiring

- **Every push to `main`** → GitHub `deploy` workflow → `uv run pytest` → `databricks bundle deploy` (job, notebooks, `src/`, dashboard). A failing test deploys nothing.
- **Every night (02:00 SGT, often 1–4 h late)** → GitHub `ingest` workflow → pull the sheet → JSON snapshot in the Volume → start `sheet_pipeline`: bronze → silver → gold.
- **The agent** runs on my laptop with my Databricks CLI login: it reads the semantic layer from the repo, sends SQL to the Serverless Starter Warehouse, and calls the model endpoint.
- **Planned (Phases 3–4):** the nightly run also loads the demo sheet into `demo_*`; a GitHub Action then exports `demo_gold` as Parquet for the public website. The private app runs inside Databricks and reads `gold` directly.

### 7.3 Request flow: "how much did I spend in March?"

```
my question → loop.py → model: "call describe_dataset('money')"
→ semantic layer back to the model → model writes SQL on monthly_summary
→ tools.check_sql (one SELECT, gold only, LIMIT) → warehouse runs it → rows back to the model
→ model: the number, in S$, plus what it includes or leaves out
```

## 8. Security and privacy rules

- **The repo is public; the data is private.** No amounts, item names, people's names, sheet ID or workspace URL in code, tests, docs or commit messages. Sheet rows are referred to by tab and row number. Test fixtures are made up.
- **Secrets only in GitHub Secrets and `~/.databrickscfg`:** the Databricks token, the Google service-account key, the sheet ID, the workspace URL. Never printed: code on GitHub logs counts only, because workflow logs are public.
- **Read-only on the sheet:** the service account is a Viewer and uses the read-only Sheets scope.
- **The agent only reads:** one `SELECT` on gold, row limit, timeout.
- **Data stays in Databricks** by default (Databricks-hosted model). An outside LLM is my decision, with names replaced by tokens first.
- **Public demos use synthetic data** with the same schema and quirks, run through the same pipeline.
- **The public website holds no credential that can read a table or start a job:** its Databricks token is scoped to model serving only, and its SQL runs on Parquet files inside the site. The real-data path is never deployed there.
- **The private app sits behind my Databricks login** and runs as its own identity with `SELECT` on `gold` only (planned; not verified on Free Edition).
- **Public usage limits:** questions per visitor per hour, questions per day for the whole site, and a maximum question length, all read from settings. When the daily limit is reached the demo pauses until the next day; the private app and the nightly pipeline don't depend on it.
- **Free tier, no billing:** the Google Cloud project has no billing account.

## 9. Roadmap

Each phase ends with something usable and a gate I can check.

**Phase 0: setup** (done 19 Oct 2026)
- Free Edition workspace, schemas and Volume; GitHub repo with deploy and ingest workflows; Google service account; nightly snapshots into `bronze.sheet_rows`.
- Done when: all month tabs land in bronze, and a second ingest adds one snapshot without duplicating. ✓ 19 Oct.

**Phase 1: pipeline** (done 30 Oct 2026)
- Silver cleaning for the 13 issues, data tests, nightly job; flags carried over from my old Power BI file (`is_reimbursable`, study year, semester); balance check.
- Done when: the recomputed balance matches the sheet. ✓ 30 Oct: every month with a `Remaining` column matches, or differs only by a sheet formula error that's been found and explained.
- Not done (optional): one long `Transactions` tab in the sheet.

**Phase 2: gold and dashboard** (done 30 Oct 2026)
- Gold fact and dimension tables, living-spend definition, AI/BI dashboard with the money map.
- Done when: living spend matches the sheet's own monthly totals. ✓ 30 Oct: 6 of 13 months match exactly, 3 differ only by `Correction` rows, and every other gap is explained row by row.
- Still open: my visual review of the dashboard.

**Phase 3: agent v1** (done 16 Dec 2026; steps in `docs/phase-3/phase-3-core.md`)
- Steps 0–10 (by 6 Nov): semantic layer, guarded tools, hand-written loop, model comparison, 55-question golden set and eval runner, fixes from the eval (47 → 53/55), Genie baseline, local chat page.
- Step 11 (16 Dec): a synthetic Google Sheet with the real sheet's habits and mess (rates from counts and shares; items, prices, names and dates made up) and an About tab saying so. The same ingest and job load it nightly into `demo_bronze` / `demo_silver` / `demo_gold`; the first run matched a laptop build row for row.
- Step 12 (16 Dec): wrap-up, open items moved to later phases.
- Done when: the agent beats Genie on the golden question set. ✓ as a tie: 53 vs 52 of 55, within the noise. The main finding: the semantic layer raised Genie from 31 to 52.

**Phase 4: public demo** (started 16 Dec 2026; steps in `docs/phase-4/phase-4-core.md`)

Goal: anyone can open a link, ask a question in plain English, and see the answer, the SQL behind it and a chart, on synthetic data. I can do the same on my real data, behind my own login. A recruiter can see what it does and how it would help a company.

Decisions (15 Dec 2026):
- Fake data goes through Databricks, the same pipeline as the real data (Phase 3 step 11).
- One app, two ways in: a public website on demo data and a private app on real data (section 2).
- No outside LLM: both use the Databricks-hosted model. The public site's token is scoped to model serving only.
- The public website reads exported Parquet files, never my workspace, so visitors can't use up the SQL warehouse or reach real tables.
- The private app runs as a Databricks App behind my Databricks login. Fallback, if Free Edition doesn't allow it: a second Streamlit Community Cloud app limited to my email.

Steps:
1. **Access check:** can Free Edition run a Databricks App, how many, and does it stop by itself? Can a token be scoped to model serving only? Both are checked before anything is built on them, like Genie in Phase 3 step 9a.
2. **Backend switch:** `ANALYST_BACKEND=databricks|duckdb`. The agent keeps writing Databricks SQL and the semantic layer stays as it is; the DuckDB backend translates each query with `sqlglot` after the same guardrails (one `SELECT`, gold tables only, `LIMIT`, timeout). Tests run the guardrails on both.
3. **Fuller agent result:** `Answer` also carries the result rows, timings and any error, for charts and logging. A general check that every number in the answer appears in a query result, flagged when it doesn't.
4. **The app:** chat with follow-up questions, clickable example questions, a chart chosen from the result's shape, a "How I got this" section (SQL, result table, steps), a "synthetic data" label and a "data as of" date, plain-word errors, and the usage limits from section 8.
5. **Dashboard page:** the views of the Databricks dashboard rebuilt in the app, so the public can use them on demo data.
6. **"For companies" page:** the problem, what was built, measured results with how they were measured, and how it maps to a company: self-serve answers for finance or ops teams, one agreed set of metric definitions, evals before release, guardrails in code.
7. **Export:** after the nightly demo run, a GitHub Action exports `demo_gold` as Parquet for the website.
8. **Private app:** deploy the app as a Databricks App on real `gold`, with its own read-only identity.
9. **Public website:** deploy to Streamlit Community Cloud with the model-only token and the limits, plus a CI check that the app starts and answers one question with a scripted fake model.
10. **README and demo GIF:** the live link and a 60–90 s GIF at the top, 3 measured results, the architecture, "try these questions". Recordings of the Databricks job and dashboard use the demo data only.

Done when: a stranger opens the link on a phone, asks 3 questions and sees answers with SQL and charts; I can ask the same on my real data through the private app; and no real data, token or workspace URL is reachable from the public site or the repo.

**Phase 5: quality you can see** (planned)
- An eval set for the demo data: the same question types (including no-data and refusal traps), answers computed from reference SQL, runnable on the DuckDB backend.
- Eval in CI on pull requests that touch the agent, the semantic layer or the evals, failing on a drop in score; a score badge in the README. The cost and model usage of one run are measured before it's switched on.
- A run log for every question (time, SQL, rows, latency, errors, guardrail blocks, thumbs up or down) and an "Agent health" page. On the public host the log resets when the site restarts, which is fine for a demo.
- Done when: the README's score comes from a saved run on demo data, and the health page shows real traffic.

**Phase 6: RAG and a second dataset** (was Phase 4)
- `search_values` (vector search on item names), few-shot SQL examples, MLflow tracing, a second dataset (workouts), CSV upload.
- Done when: the agent answers a question across money and workouts.

**Phase 7: stretch** (optional)
- Port the transformations to dbt; run gold on a 30-day Snowflake trial. Done when the same models run on two warehouses.
- An MCP server exposing the agent's tools through the same guardrails.
- Weekly insights: unusual categories found in SQL, summarised by the model from those rows only.
- A simple month-end forecast, only once there's enough history to test it honestly.

## 10. Testing

- `uv run pytest`: transform tests on a small fake workbook with the same quirks as the real sheet (local Spark), gold tests, and agent tests with a scripted fake model (no network).
- Runs on my laptop and again on GitHub before every deploy.
- On Databricks: silver data tests and gold consistency tests run inside the job, before any table is overwritten.
- Checks against real data are run by hand (read-only queries) and recorded in the build logs as counts and pass/fail, never amounts.

## 11. Open questions

- **Read-only identity for the agent:** today `run_sql` runs with my own login, guarded by the SQL parser. A separate identity with SELECT on gold only would be stronger. A Databricks App gets its own identity, so Phase 4 may settle this. Not verified whether Free Edition supports it.
- **Dashboard rendering:** every widget was accepted by Databricks, but nobody has looked at the money map (Sankey) rendered yet.
- **Sharing on Free Edition:** whether I can add other users to the workspace. Not verified, and no longer needed: the public website (Phase 4) replaces sharing the workspace.
- **Databricks Apps on Free Edition:** allowed: up to 3 apps, each stops by itself 24 h after a start or deploy (Free Edition limits page; the Apps page is in my workspace, 16 Dec). Fine for the private app; not for the always-on public site. Running one is not yet verified (step 8).
- **A token limited to the model:** the token form offers a `model-serving-inference` scope (query endpoints only). Verified 16 Dec: a token with only `model-serving-inference` at **Full access** asks the model, and `demo/check_token.py` showed it refused on SQL, warehouses, tables, Volumes, jobs, apps and tokens. Read-level scopes can't send the POST a model call needs.
- **Model allowance under public use:** how many visitor questions a day the Free Edition model allowance takes, and whether hitting it affects anything beyond the model. Not verified; the site's daily limit is set low until measured.
- **Demo schemas or a demo catalog:** the demo uses separate schemas (`demo_bronze` …) in the `workspace` catalog, which works (16 Dec). Whether Free Edition allows a second catalog is not verified; not needed for now.
- **Streamlit Community Cloud with uv:** whether it installs from `uv.lock` directly or needs a `requirements.txt` exported by `uv export`. Not verified.
- **Why Databricks blocked compute** (27–29 Oct and 6 Nov – 12 Dec): no notice or email explained it either time.
- **Two money-in rows** whose meaning I haven't confirmed (one in `3/26`, one in `10/25`): are they paybacks or work money? They're treated as paybacks for now.
- **One long `Transactions` tab** in the sheet from now on: optional, my call.
- **Base currency and categories:** SGD with THB as a display conversion? Keep the 8 categories, or split Food?
- **dbt or PySpark:** built in PySpark for now; dbt is a Phase 5 option.
- **Local Databricks CLI** is older than the one GitHub uses; deploys work but print a warning.

## Appendix A: Verified facts (my workspace and data, 19 Oct – 16 Dec 2026)

- **Sheet:** 13 month tabs and 2 template tabs; column layout changes three times; the first tab has no `Remaining` column.
- **Ingest:** reads every tab in ~1 minute; a nightly run uses about 0.5 DBU, far inside the free limit.
- **GitHub schedule:** the 02:00 SGT cron actually started between about 04:20 and 06:30 SGT.
- **Databricks block (27–29 Oct):** new job runs were refused account-wide ("Triggering new runs … disabled temporarily"). Not caused by usage (steady ~0.5 DBU/day). Snapshots still landed; one manual run on 30 Oct caught up.
- **Race between workflows:** an ingest started right after a push can run the job before the deploy finishes, using the old job definition.
- **Balance check:** every month with a `Remaining` column either matches or differs only by one of 6 sheet formula errors (a row that never subtracts its expense, or skips the row above). Some `Correction` rows only patched these errors.
- **Gold vs sheet totals:** 6 of 13 months match exactly; 3 differ only by `Correction` rows; the rest are explained row by row (a stale formula, a reimbursable row, shared meals).
- **Hosted models (30 Oct):** Qwen 3.5 122B, GPT-OSS 120B and Llama 4 Maverick answered 4 test questions with correct numbers; Llama 4 once said "S$0" for a month with no data; Llama 3.3 70B got the first question wrong. One listed endpoint was retired.
- **Dashboards as code:** the CLI deploys a `.lvdash.json` dashboard from the bundle; the warehouse is looked up by name.
- **Second Databricks block (6 Nov – 12 Dec):** every nightly job start was refused with the same "disabled temporarily" message; model calls ("cannot create or query foundation model endpoints") and the SQL warehouse were refused too. The sheet upload kept working, so snapshots kept landing. It lifted by itself on 12 Dec; one manual `ingest` run loaded the backlog, and the nightly runs on 13 and 14 Dec succeeded. No email or workspace notice explained it.
- **Token auto-scoping (19 Nov):** Databricks narrowed my token from all APIs to the ones it had used (workspace, jobs, files, sql, unity-catalog, dashboards, model-serving, genie). Every call in the repo is covered, and `bundle validate` still passes. It was not the cause of the block, which started 13 days earlier.
- **Notification recipient rules (from 30 Jan 2027):** no effect; the job has no email notifications.
- **Demo through the pipeline (16 Dec):** one job, a `dataset` job parameter (`real` / `demo`); the demo's silver built on Databricks matched a laptop build of the same seed row for row. A service account can write to a sheet shared with it as Editor; Google lets a key file be downloaded only once.

## Appendix B: Tech stack

| Tool | What for |
| --- | --- |
| Google Sheets API | Reading the sheet (read-only scope) |
| GitHub Actions | Nightly ingest; test-then-deploy on every push |
| Databricks Free Edition | Unity Catalog, Volumes, Delta tables, serverless jobs, SQL warehouse, AI/BI dashboards, model serving |
| Databricks Asset Bundles + CLI | Deploying the job and the dashboard from the repo |
| Python 3.12 + uv | Code and pinned dependencies (`uv.lock`) |
| PySpark | Silver and gold transformations; local Spark for tests |
| pytest + JDK 21 | Tests, locally and on GitHub |
| sqlglot | Parsing the agent's SQL for the guardrails |
| PyYAML | Reading the semantic layer |
| databricks-sdk | The agent's calls to the warehouse and the model |

## Appendix C: Feature backlog

| Feature | What it does | What I learn |
| --- | --- | --- |
| Runway | "At this month's rate, my balance lasts N days" | Window functions, metric definitions |
| Personal price index | How the price of repeat items changes over time | Slowly changing data |
| Weekly digest | An LLM-written summary every Sunday | Scheduled jobs, grounding text in SQL results |
| Anomaly alerts | Days far above my rolling average | Statistics in SQL, alerting |
| Month-end forecast | Projected spend by month end | Simple time-series modelling, MLflow |
| Chat-to-log | Send "chicken rice 5.5" to a bot and it becomes a sheet row | Structured output and validation |
| Receipt photo → row | A vision model extracts item, amount and date | Multimodal extraction |
| Auto-categoriser | Suggests a category for new items | Embeddings, classification |
| Real FX layer | Daily SGD → THB rates | External reference data |
| CSV upload | Any CSV becomes a dataset the agent can query | Schema inference, metadata catalogues |
| Cross-dataset questions | "Do I spend more on food on gym days?" | Joining domains on a shared date dimension |

## Sources

- [Databricks Free Edition limitations](https://docs.databricks.com/aws/en/getting-started/free-edition-limitations): quotas, outbound internet, Apps, vector search
- [Databricks Free Edition overview](https://docs.databricks.com/aws/en/getting-started/free-edition): included features
- [Databricks Apps](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/): hosting the private app inside the workspace (Phase 4)
- [Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud): hosting the public website (Phase 4)
- [Databricks Community: Free Edition outbound internet blocked](https://community.databricks.com/t5/data-engineering/free-edition-outbound-internet-suddenly-blocked-error/m-p/132638): why data is pushed in from outside
