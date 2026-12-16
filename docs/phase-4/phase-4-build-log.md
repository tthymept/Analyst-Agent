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

## Concepts

- **Least privilege:** give each credential only what its job needs. The public site's job is asking the model, so its token can do nothing else; if it leaks, that's all it can do.
- **Token scopes:** the list of API areas a Databricks token may call (`sql`, `jobs`, `model-serving-inference`, …). A call outside them is refused before it runs.
- **Auto-scoping:** Databricks watched which APIs my token used for 30 days, then limited it to those. Why it can't list apps now.
- **Proving a negative:** to show a token *can't* do something, try it and check the refusal is about permission, not an unrelated error.
- **DuckDB:** a database engine that runs inside your Python program (no server), fast on files like Parquet.
- **Parquet:** a column-based file format for tables; small, typed, and readable by Spark, DuckDB and pandas alike.
- **SQL dialect / transpiling:** Databricks and DuckDB speak slightly different SQL; `sqlglot` rewrites one into the other.
- **Backend switch:** one setting (`ANALYST_BACKEND`) picks where the same code runs, so the public site and the private app share everything else.
- **Equivalence test:** run the same inputs through two implementations and require the same outputs; here 57 queries on Spark vs DuckDB.
- **Defence in depth:** a second lock behind the first: even if a query got past `check_sql`, DuckDB itself can't open files.
- **Databricks Apps:** a web app hosted inside the workspace, behind the Databricks login, with its own identity (a *service principal*). Free Edition: up to 3, each stops after 24 h.
