# Phase 4 build log: public demo

Every step in detail: what was built, why, how it was checked, and the commit. The short version is `phase-4-core.md`.

## Step 1: access check

Like Genie in Phase 3 step 9a: check what Free Edition allows before building on it. Two questions decide the design.

### 1a: findings, and a script that proves a token's limits (`demo/check_token.py`)

**Databricks Apps (for the private app on real data).** Checked 16 Dec 2026:

- My workspace has the Apps page (moved out of Compute into its own "Databricks Apps" area), with a **Create app** button and 0 apps. Not created one yet.
- Databricks' Free Edition limits page: **up to 3 apps** per account, and an app **stops by itself 24 hours** after it's started, updated or redeployed; the owner can restart it any time.
- What that means: fine for a private app only I use (start it when I need it). Not usable for the public website, which must always be up; that stays on Streamlit Community Cloud as planned.
- My current token can't even list apps: since Databricks auto-scoped it in November, it lacks the `apps` scope. The private app will need either a token with that scope or deploys through the UI/bundle with a new token (step 8).

**A token that can only ask the model (for the public website).** The token form (Settings → Developer → Access tokens → Generate new token → Other APIs → Add scope) offers:

- `model-serving`: operations on model serving endpoints (create, change, query).
- `model-serving-inference`: **only query** endpoints for real-time inference. This is the one: it can ask the model, nothing more.

Nothing was created: the form was opened, read and cancelled.

**The check script.** A scope's name isn't proof, so `src/analyst_agent/demo/check_token.py` tries everything a leaked token could be used for. It passes only if the model answers and every other call is refused for lack of scope or permission:

| Must work | Must be refused |
| --- | --- |
| Ask the model (one 10-token reply) | Run SQL on the warehouse; list warehouses; list the gold tables; read the bronze Volume; list jobs; list apps; list tokens |

A call that fails for another reason (a timeout, a typo) counts as a fail, not a pass: only a refusal proves the limit. It prints pass/fail per check, never data, and it uses my normal login only to look up the workspace URL and the warehouse id. Run it again whenever the token is renewed.

Checked: 4 tests without a network (a model-only token passes; a token that can run SQL fails; a token that can't reach the model fails; a failure for another reason isn't a pass). The script stops with a clear message if `DEMO_MODEL_TOKEN` isn't set. **Not yet run on a real scoped token:** that's 1b.

**Also found:** my main token (`money-analyst`, 90 days) **expires 17 Jan 2027**. It's used by `~/.databrickscfg` and the GitHub secret `DATABRICKS_TOKEN`; both need the new one before then, or the nightly run stops.

Test:

```powershell
uv run pytest tests/demo/test_check_token.py
```

Expect 4 passed.

Commit, short version:

```
git add src/analyst_agent/demo/check_token.py tests/demo/test_check_token.py docs
git commit -m "feat(demo): add check that a token can only query the model"
```

Commit with a body:

```
git add src/analyst_agent/demo/check_token.py tests/demo/test_check_token.py docs
git commit -m "feat(demo): add check that a token can only query the model" -m "- passes only if the model answers and data, job, app and token calls are refused
- a failure for another reason is not counted as a refusal
- phase 4 docs started: apps on free edition (3, stop after 24 h), model-serving-inference scope"
```

### 1b: the check on real tokens

**First try, a 1-day token with only `model-serving-inference`** (16 Dec): 7 of 7 forbidden calls refused, but the model call was refused too: *"Provided access token does not have required scopes: model-serving"*. So the narrow inference scope doesn't cover calling Databricks' built-in models through `/serving-endpoints/<name>/invocations`; that route needs `model-serving`.

Two fixes to the script from this run: a failure now shows Databricks' own error text (the first version showed only the error type, which didn't say why); and that text is cut before the SDK's `Config: host=..., account_id=...` suffix, so the workspace URL can't reach a log. 5 tests.

Each scope has a level in the token form: **Read** or **Full access**. All four tries used 1-day tokens, auto-scope off:

| Try | Scopes | Ask the model | 7 forbidden calls |
| --- | --- | --- | --- |
| 1 | `model-serving-inference` (Read) | refused: "required scopes: model-serving" | all refused |
| 2 | `model-serving` (Read) | refused: "required scopes: model-serving-inference" | all refused |
| 3 | both (Read) | refused: Read scopes "cannot send a POST request to this endpoint" | all refused |
| 4 | `model-serving-inference` (**Full access**) only | **answered** | all refused |

The lesson: asking a model is a POST request, and Read-level scopes can only send GETs. The first two error messages named a scope the token lacked, which pointed the wrong way; the third said what was really wrong.

**The public website's token:** `model-serving-inference`, Full access, nothing else, auto-scope off. For this scope, Full access means sending questions to serving endpoints; it can't create, change or delete them (that's `model-serving`). The real one is made in step 9, and the check is run on it again then.

Test tokens: delete them in Settings → Developer → Access tokens (they expire after a day anyway).

Commit, short version:

```
git add src/analyst_agent/demo/check_token.py tests/demo/test_check_token.py docs
git commit -m "fix(demo): show the reason in token check, never the workspace url"
```

Commit with a body:

```
git add src/analyst_agent/demo/check_token.py tests/demo/test_check_token.py docs
git commit -m "fix(demo): show the reason in token check, never the workspace url" -m "- failures show databricks' error text, cut before the sdk's Config: host=... suffix
- step 1 done: model-serving-inference at full access asks the model, 7 other calls refused
- read-level scopes can't POST, so they can't ask a model"
```

## Step 2: the backend switch (`agent/duckdb_backend.py`, `agent/tools.py`)

The public website can't use the SQL warehouse (it would need a token that reads data, and visitors would use up my compute). So the agent learns a second place to run its queries: **DuckDB**, a database engine that runs inside the Python process, on Parquet copies of the demo gold tables.

```
the model writes Databricks SQL
   -> check_sql (unchanged: one SELECT, gold tables only, LIMIT 200)
   -> ANALYST_BACKEND=databricks (default): the SQL warehouse, as before
   -> ANALYST_BACKEND=duckdb: sqlglot translates it to DuckDB SQL -> DuckDB on Parquet (ANALYST_DUCKDB_DIR)
```

- **The agent and the semantic layer don't change.** The model keeps writing Databricks SQL; only the place it runs changes. One prompt, one set of rules, one set of evals.
- **Translation with `sqlglot`:** the same library that parses the SQL for the guardrails also rewrites it from the Databricks dialect to DuckDB's (`COLLECT_SET`, date functions, `DATE'...'` literals). Table names lose `workspace.gold.`, which `check_sql` has already verified.
- **Same result shape:** every value comes back as a string, like the Databricks API, so the agent sees one format.
- **Locked down:** the tables are copied into memory, then DuckDB's file access is switched off and its settings locked. A query can't read another file, load an extension, or switch access back on, even if it got past `check_sql`.
- **A timeout** (30 s) by interrupting the query from a timer, since DuckDB has none of its own.

**The proof that it gives the same answers:** a test builds gold from the fake workbook with the real Spark code, saves it as Parquet, and runs all 55 golden reference queries that have SQL plus the semantic layer's examples (57 queries) twice: on Spark SQL, standing in for Databricks, and on DuckDB through the backend. Every result matches (numbers to 6 significant digits, lists as sets, order kept only when the query has `ORDER BY`). 56 of the 57 return rows, so the match means something; the empty one is q08, empty on the real data too.

Checked: 60 tests (57 query pairs, file access refused after loading, the switch and its guardrails, a clear error when the data is missing). The first version took 8 minutes because every Spark query recomputed the pipeline; computing gold once brought it to about 1 minute. **Not yet run on the real `demo_gold`:** that needs the export (step 7).

Test:

```powershell
uv run pytest tests/agent/test_duckdb_backend.py
```

Expect 60 passed (about 1 minute). The whole suite is now about 2.5 minutes.

Commit, short version:

```
git add pyproject.toml uv.lock src/analyst_agent/agent tests/agent docs
git commit -m "feat(agent): add duckdb backend that runs the same guarded sql"
```

Commit with a body:

```
git add pyproject.toml uv.lock src/analyst_agent/agent tests/agent docs
git commit -m "feat(agent): add duckdb backend that runs the same guarded sql" -m "- ANALYST_BACKEND=duckdb runs check_sql'd queries on parquet, translated by sqlglot
- tables copied into memory, then file access off and settings locked
- 57 golden and example queries give the same results on spark and duckdb"
```

## Step 7a: export the demo gold tables (`demo/export_gold.py`), done before step 3

Moved ahead of steps 3–6 so the app is built and tried on the real demo data from the start, not on test data.

`uv run export-demo` copies the four `demo_gold` tables out of Databricks into `data/demo_gold/` (git-ignored) as Parquet, plus `export.json`: where from, when, rows per table, and the newest transaction date, for the app's "data as of" label.

- **Demo only, by construction:** the schema is fixed in the code (`datasets.schema("demo", "gold")`), not an option, so no flag or typo can export my real `gold`. A test checks every statement targets `workspace.demo_gold`.
- **Typed:** the warehouse returns each table in Arrow format (`ARROW_STREAM`) so dates stay dates and numbers stay numbers. Arrow only comes through download links (`EXTERNAL_LINKS`; inline results must be JSON, found by trying). The links are pre-signed and short-lived, so no Databricks token is sent with them. Bigger tables come in several chunks; all are joined.
- **Waits for a sleeping warehouse** (up to 5 minutes) instead of failing.
- `pyarrow` moved from the dev tools to the main dependencies, since the export (and later the app) needs it at run time.

Checked: 2 tests without a network (demo_gold only, all 4 tables, two chunks joined, dates kept as dates, the as-of note; the schema isn't a parameter). Run for real on 16 Dec (read-only): 4 tables, about 85 KB, `fact_transaction` 1,390 rows, the same count as the first demo run. Then the agent answered a question from these files with `ANALYST_BACKEND=duckdb`: 2 SQL queries, an answer with the demo's numbers, 11 s, no SQL warehouse involved.

**Not done yet (7b):** the nightly run publishing the files where the public website can fetch them. That changes GitHub, so it comes with the deploy steps.

Test:

```powershell
uv run pytest tests/demo/test_export_gold.py
uv run export-demo
$env:ANALYST_BACKEND = "duckdb"; uv run ask --sql "How much did I spend on food in March 2026?"; Remove-Item Env:ANALYST_BACKEND
```

Expect 2 passed; `Exported 4 tables from workspace.demo_gold: ...`; then an answer from the demo data (the SQL panel shows the queries).

Commit, short version:

```
git add pyproject.toml uv.lock src/analyst_agent/demo/export_gold.py tests/demo/test_export_gold.py docs
git commit -m "feat(demo): export demo gold as parquet for the duckdb backend"
```

Commit with a body:

```
git add pyproject.toml uv.lock src/analyst_agent/demo/export_gold.py tests/demo/test_export_gold.py docs
git commit -m "feat(demo): export demo gold as parquet for the duckdb backend" -m "- uv run export-demo: 4 tables as typed parquet plus export.json (as-of note)
- demo_gold is fixed in code, so the real gold can't be exported
- arrow through pre-signed links, chunks joined, waits for a sleeping warehouse
- agent answered from the export with ANALYST_BACKEND=duckdb"
```

## Step 3: a fuller answer, and every number checked (`agent/loop.py`, `agent/grounding.py`)

The app needs more than the answer's text, and "the model never does arithmetic" was only a line in the prompt.

**`Answer` now carries** (the old `text`, `sql`, `steps` are unchanged, so the CLI, evals and chat page keep working):

| Field | What | For |
| --- | --- | --- |
| `queries` | each query that ran, with its columns, rows and time | the app's chart and "How I got this" table |
| `model_seconds`, `sql_seconds` | time waiting for the model / running SQL | a health page later; `uv run ask` prints both |
| `error` | the model or a tool failed, in one plain line (no workspace URL) | the app shows a friendly message instead of crashing |
| `unsupported` | numbers in the text that no query result backs up | a warning badge in the app; `uv run ask` prints it |

**The number check** (`grounding.py`): every number written in the answer must appear in a query result, to the cent or rounded the way the answer writes it (S$1,235 for 1234.56, 68.7% for 68.66), with a result's dates split into year, month and day, the question's own numbers, and a sign flipped in words ("S$12.50 more" for −12.5). Always allowed, as context rather than figures: whole numbers 0–10 ("top 3") and years written as years ("January–May 2026", but not "S$2026"). It flags; it doesn't block. The evals now use the same number reader, so there's one definition.

**Errors no longer crash the loop:** a failed model call (network, quota, a blocked workspace) returns an answer saying so; a tool that raises sends the error back to the model, like a bad query does.

**Tried on the demo data** (DuckDB backend, 16 Dec), 7 questions. The first run flagged "2026" in "Y1S2 (January–May 2026)", context the model added from the semantic layer, so years are now allowed. After that, one flag, and a real one: "I spent more per day in Y1S1 (S$26.74) than in Y1S2 (S$24.16), **by S$2.58**". The model subtracted itself instead of asking SQL. The number happens to be right, but it's exactly what the rule forbids, and now it's visible.

Checked: 8 grounding tests (copied, rounded, sign-flipped, computed-by-the-model, made-up, dates, years, no results) and 3 new loop tests (results and timings carried and a made-up number flagged; a model failure gives a plain answer without the workspace URL; a tool crash goes back to the model). Also seen: the first model call of the day took 70 s, the rest 4–6 s, so the app should say it's thinking.

Test:

```powershell
uv run pytest tests/agent -k "not duckdb"
$env:ANALYST_BACKEND = "duckdb"; uv run ask "Did I spend more per day in Y1S1 or Y1S2, and by how much?"; Remove-Item Env:ANALYST_BACKEND
```

Expect 59 passed (about 3 s). The question may or may not show the ⚠ line, depending on whether the model asks SQL for the difference this time; the time line now splits model and SQL.

Commit, short version:

```
git add src/analyst_agent/agent tests/agent docs
git commit -m "feat(agent): carry query results in answers and flag unbacked numbers"
```

Commit with a body:

```
git add src/analyst_agent/agent tests/agent docs
git commit -m "feat(agent): carry query results in answers and flag unbacked numbers" -m "- Answer adds queries (rows, time), model/sql seconds, error, unsupported numbers
- grounding.py: each number must come from a result, the question or a date
- model and tool failures become plain answers, never a crash or a workspace url
- caught on demo data: a difference the model computed itself"
```

## Step 4: the app

The Phase 3 chat page (`app/chat.py`) grows into the app, in three parts so each can be tried before the next: 4a the page itself (modes, examples, follow-ups), 4b charts and "How I got this", 4c usage limits and polish.

### 4a: demo or real, example questions, follow-ups (`app/chat.py`, `agent/loop.py`)

- **Two modes, one switch.** `ANALYST_BACKEND=duckdb` is the demo (the exported Parquet files); anything else is my real gold tables on Databricks. The page says which at the top: the demo shows "Synthetic demo data ..." with "Data up to ..., exported ..." from `export.json`; the real mode says it runs on this laptop only.
- **Example questions** as buttons when the chat is empty (six for the demo, including a no-data trap, June). They disappear as soon as a question is on its way.
- **Follow-ups.** `ask()` takes an optional `history`: the last 3 turns go to the model as earlier messages, each answer with the SQL it ran, so "and in April?" can reuse the March query. Old result rows aren't sent (long and slow); a follow-up that needs numbers queries again. Numbers already said in the conversation count as backed for the number check. Without `history`, `ask()` behaves exactly as before.
- **Memory lives in the browser tab only** (`st.session_state`). Nothing is stored on the server; a refresh or the **New chat** button forgets it.
- **Friendly errors.** A failure shows a plain message. The technical detail (already stripped of the workspace URL) is shown only in real mode, on my laptop; the public demo never shows it.

Tried in Chrome on the demo data (16 Dec): the page shows the demo label and as-of date; an example click asked "How much did I spend in March 2026?" and answered from the demo data with its SQL; "and in April?" was understood as April 2026 living spend (2 steps, 3.3 s, reusing the March query); New chat cleared the page; the June example answered "no data", not S$0.

**Found: the first question of a chat took 65–69 s, twice**; the follow-up took 3 s. SQL takes under a second, so the time is on the model side. Not measured yet where exactly (the new model/SQL timings will show it). A minute is too long for a visitor, so it's the first thing to look at before going public.

Checked: 7 page tests (answer and SQL shown, follow-ups get the earlier turns, New chat forgets, an example can be clicked, the demo label with its as-of date, failure details hidden in demo mode, a crash inside `ask` is still a message) and 1 loop test (only the last 3 turns go to the model, with their SQL; a number from an earlier answer is backed, a new one isn't).

Test:

```powershell
uv run pytest tests/agent -k "not duckdb"
uv run export-demo                       # if data/demo_gold is missing
$env:ANALYST_BACKEND = "duckdb"; uv run streamlit run app/chat.py
```

Expect 62 passed. The page opens in the browser: click an example, then type a follow-up like "and in April?". Close with Ctrl+C, then `Remove-Item Env:ANALYST_BACKEND` to get the real mode back.

Commit, short version:

```
git add app src/analyst_agent/agent tests/agent docs
git commit -m "feat(app): demo and real modes, example questions and follow-ups"
```

Commit with a body:

```
git add app src/analyst_agent/agent tests/agent docs
git commit -m "feat(app): demo and real modes, example questions and follow-ups" -m "- ANALYST_BACKEND picks the demo (parquet) or my real gold; the page labels it
- ask() takes the last 3 turns with their sql, so follow-ups work
- memory stays in the browser tab; New chat forgets it
- friendly errors; technical details only in real mode"
```

### 4b: a chart from the result's shape, "How I got this", the ⚠ badge (`charts.py`, `app/chat.py`)

**The chart is picked from the result alone** (`src/analyst_agent/charts.py`, pure functions, tested), never from the question, so the model doesn't have to describe a chart. Values arrive as text from both backends, so each column's kind (date, number, whole number, text) is read from its values.

| Result shape | Drawn as |
| --- | --- |
| 1 row of numbers | big numbers (`st.metric`); money columns as S$ |
| a date column + numbers, up to 40 rows | bars in date order, **with an empty, labelled slot for each month (or day) in between that has no data** |
| a date column + numbers, more rows | a line (daily series) |
| a text column + numbers | sideways bars in the query's own order (a top 5 stays ranked), at most 20 |
| a whole-number label (`study_year`) + numbers | bars |
| anything else | no chart; the text and the table say enough |

**The no-data rule shaped the time chart.** Tried in Chrome on "Show my living spend for each month":

1. A line chart drew straight through December and June, which have no data: it looked like continuous spending.
2. Bars on a time axis showed the gaps, but the axis stretched from 2024 to 2028 and below zero.
3. Bars per month with the missing months filled in: Streamlit's `st.bar_chart` silently dropped the empty months from the axis.
4. Fixed by drawing this one chart with an explicit Vega-Lite spec that lists every month on the axis. December 2025 and June 2026 now show as empty, labelled slots, with the caption "An empty slot means no data that month (not S$0)".

**"How I got this"** (closed until clicked) replaces the old SQL box: each query with its time and row count, the SQL (wrapped), the result table, and a line splitting the time between the model and SQL. On the first try it showed *model 69.8 s, SQL 0.40 s*: the slow first answer is all model time.

**The ⚠ badge:** when the number check (step 3) finds a number no result backs up, a warning names it and points to "How I got this".

Tried in Chrome on the demo data (17 Dec): "top 5 food items" drew ranked sideways bars with the 5-row table underneath; "living spend for each month" drew monthly bars with the two no-data months as empty slots. Answer times: 70 s, 9 s, 83 s, 21 s; the model wait varies a lot.

Also learned: Streamlit reloads the page file when you interact, but not code it imports from `src/`. After changing `charts.py`, the server had to be restarted to pick it up.

Checked: 11 chart tests (column kinds from text; metric; months as bars in date order; a missing month as an empty slot, not zero; a long daily series as a line; bars keep the query order; study year as a label; at most 20 bars; no chart for text-only results; the last chartable query wins; money formatting) and 4 more page tests (each query with its table; one number as a metric; months get a chart; the ⚠ badge).

Test:

```powershell
uv run pytest tests/test_charts.py tests/agent/test_chat_app.py
$env:ANALYST_BACKEND = "duckdb"; uv run streamlit run app/chat.py
```

Expect 22 passed. On the page, try "What are my top 5 food items by money spent?" and "Show my living spend for each month", then open "How I got this".

Commit, short version:

```
git add src/analyst_agent/charts.py tests/test_charts.py app tests/agent docs
git commit -m "feat(app): pick charts from result shape, add how i got this"
```

Commit with a body:

```
git add src/analyst_agent/charts.py tests/test_charts.py app tests/agent docs
git commit -m "feat(app): pick charts from result shape, add how i got this" -m "- charts.py picks metric, monthly bars, line or ranked bars from the result alone
- a month with no data is an empty labelled slot, never a line through it
- how i got this: each query's sql, table and time, model vs sql seconds
- warning badge for numbers no query result backs up"
```

## Concepts

- **Least privilege:** give each credential only what its job needs. The public site's job is asking the model, so its token can do nothing else; if it leaks, that's all it can do.
- **Token scopes:** the list of API areas a Databricks token may call (`sql`, `jobs`, `model-serving-inference`, …). A call outside them is refused before it runs.
- **Auto-scoping:** Databricks watched which APIs my token used for 30 days, then limited it to those. Why it can't list apps now.
- **Proving a negative:** to show a token *can't* do something, try it and check the refusal is about permission, not an unrelated error.
- **DuckDB:** a database engine that runs inside your Python program (no server), fast on files like Parquet.
- **Parquet:** a column-based file format for tables; small, typed, and readable by Spark, DuckDB and pandas alike.
- **SQL dialect / transpiling:** Databricks and DuckDB speak slightly different SQL; `sqlglot` rewrites one into the other.
- **Backend switch:** one setting (`ANALYST_BACKEND`) picks where the same code runs, so the public site and the private app share everything else.
- **Export / snapshot for serving:** copy finished tables out of the warehouse once, then serve many reads from the copy. Fresh as of the last export.
- **Arrow:** a typed, column-based format for moving tables between programs without converting to text.
- **Pre-signed link:** a URL that carries its own short-lived permission to download one file; no login needed, and it expires.
- **Grounding check:** verifying that what a model says is backed by the data it was given (here, every number by a query result), instead of trusting the prompt.
- **Flag, don't block:** a check that warns the reader rather than hiding the answer, because a false alarm costs less than a missing answer.
- **Graceful failure:** an error becomes a plain message the user can act on, not a crash or a stack trace.
- **Session state:** Streamlit reruns the whole page on every click; `st.session_state` is the per-tab memory that survives the reruns. Gone on refresh.
- **Conversation history:** earlier messages sent along with the new question, so the model can resolve "and in April?". Kept short (3 turns) for speed and accuracy.
- **Choosing a chart from data shape:** the kinds of columns (date, number, text) decide the chart, so no one has to ask for one, and the rule can be tested.
- **Vega-Lite:** the chart language behind Streamlit's charts; writing the spec directly gives control the shortcuts don't (here, every month on the axis).
- **Module reloading:** a running app reloads the page file, not the libraries it imports; restart after changing `src/`.
- **Equivalence test:** run the same inputs through two implementations and require the same outputs; here 57 queries on Spark vs DuckDB.
- **Defence in depth:** a second lock behind the first: even if a query got past `check_sql`, DuckDB itself can't open files.
- **Databricks Apps:** a web app hosted inside the workspace, behind the Databricks login, with its own identity (a *service principal*). Free Edition: up to 3, each stops after 24 h.
