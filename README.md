# Analyst Agent

A personal data platform: my expense tracker (Google Sheets) → Databricks (bronze / silver / gold) → dashboard → an LLM data-analyst agent that answers questions in plain English.

**Status (16 Dec 2026): Phases 0–3 done.** The pipeline cleans and tests the sheet every night, the gold tables
reconcile with the sheet's own totals, an AI/BI dashboard reads from them, and the analyst agent answers questions
with SQL it writes itself. **Next, Phase 4:** a public demo website on synthetic data, and a private app on my real data.

**Results so far**

- **Agent vs Databricks Genie** on 55 golden questions (numbers, no-data traps, questions it should refuse):
  agent **53/55**, Genie with the same semantic layer **52/55**, Genie with tables only **31/55**. A tie, and the
  lesson: writing the metric definitions down once is what made both good.
- **Pipeline:** every month's recomputed balance matches the sheet, or differs only by a sheet formula error that's
  been found and explained.
- **Demo data:** a synthetic sheet with my spending habits and my sheet's mess (none of my real items, amounts or
  names) goes through the same pipeline every night; the first run matched a laptop build row for row.

**Docs:** [`docs/`](docs/) holds the full plan (`project-plan.md`), a short overview and a step-by-step build log
per phase (`phase-N/`), and [`setup.md`](docs/setup.md) for running it yourself.

## The big picture

Four platforms, each with one job. GitHub is the hub that connects the other three.

```mermaid
flowchart LR
    subgraph Laptop["💻 Laptop (VS Code)"]
        code[Write code]
    end
    subgraph GitHub["🐙 GitHub"]
        repo[(Repo<br/>tthymept/Analyst-Agent)]
        deploy[deploy workflow<br/>on every push]
        ingest[ingest workflow<br/>daily 02:00 SGT]
        secrets[[GitHub Secrets]]
    end
    subgraph Google["📊 Google"]
        sheet[Expense sheet]
        demo[Demo sheet<br/>synthetic]
    end
    subgraph Databricks["🧱 Databricks"]
        volume[(Volumes<br/>bronze.raw, demo_bronze.raw)]
        job[sheet_pipeline job<br/>dataset = real / demo]
        layers[(bronze → silver → gold<br/>demo_bronze → … → demo_gold)]
        dash[AI/BI dashboard]
        model[Hosted LLM]
    end
    agent[Analyst agent<br/>uv run ask, chat page]

    code -- git push --> repo
    repo --> deploy -- bundle deploy --> job
    repo --> ingest
    secrets -.-> deploy & ingest
    sheet & demo -- Sheets API --> ingest
    ingest -- upload JSON snapshot --> volume
    ingest -- bundle run --> job
    volume --> job --> layers --> dash
    agent -- SQL on gold --> layers
    agent <--> model
```

| Platform | Its job | How it's linked |
|---|---|---|
| **Google Sheets** | Where I type my expenses (the source of truth), plus a synthetic demo sheet | A Google Cloud *service account* (a robot account) has **Viewer** access to my sheet, so it can read but never edit it. It's an Editor only on the demo sheet, which code rebuilds |
| **GitHub** | Stores the code and runs the automation (GitHub Actions) | Holds 5 secrets that let it log in to Google and Databricks |
| **Databricks** | Stores the data and runs the processing | GitHub logs in with a personal access token, deploys the job and starts it |
| **Laptop / VS Code** | Where I write and test code | `git push` sends code to GitHub; the Databricks CLI lets me deploy and test directly |

## How data flows

Every night at 02:00 Singapore time:

1. **Pull.** The GitHub `ingest` workflow runs `uv run ingest-sheet` (`src/analyst_agent/ingest/pull_sheet.py`).
   It logs in to Google as the service account, then reads **every tab** three ways:
   - `raw`: real numbers, with dates as day counts (unambiguous)
   - `formatted`: what you see on screen (`1/10/2026`, `S$5.70`)
   - `formula`: the formulas themselves
2. **Land.** It saves all of that as one JSON file (a *snapshot*) in the Databricks Volume
   `workspace.bronze.raw/google_sheets/`. A Volume is a folder for files.
3. **Load (bronze, append).** It starts the Databricks job `sheet_pipeline`. Its first task
   (`databricks/notebooks/bronze/load_snapshots.py`) **appends** any snapshot not loaded yet to `workspace.bronze.sheet_rows`,
   one row per sheet row, unchanged. Snapshots already loaded are skipped, so re-running is safe.
4. **Clean (silver, full rebuild).** The second task (`databricks/notebooks/silver/build_transactions.py`) rebuilds
   `workspace.silver.transactions` from scratch from the **newest** snapshot, runs data tests, and only overwrites
   the table if they pass. See [Silver: `transactions`](#silver-transactions).
5. **Gold (full rebuild).** The third task (`databricks/notebooks/gold/build_gold.py`) rebuilds the gold tables from silver,
   checks they agree with each other, and only then overwrites them. See [Gold](#gold-metrics-for-the-dashboard-and-the-agent).
6. **Demo.** The same two steps run again for the synthetic demo sheet: `ingest-sheet --dataset demo`, then the
   same job with `dataset=demo`, into `demo_bronze` → `demo_silver` → `demo_gold`. Same code, separate schemas.

**Append or redo?** Both, on purpose. Bronze only ever grows: it keeps every daily snapshot, so you can see what
the sheet looked like on any day, even after you edit old rows. Silver is thrown away and rebuilt each night from
the latest snapshot. The sheet is small (~1,700 rows), so a full rebuild takes seconds and can never drift out of
sync with the sheet the way an incremental update could.

And separately, **deploy**: every push to `main` runs the `deploy` workflow. It runs the tests first, then
`databricks bundle deploy`, so Databricks always has the latest code that passed its tests. No need to run
`databricks bundle deploy` by hand. Deploying only updates the code: the tables change at the next nightly run, or
straight away with `gh workflow run ingest`.

> Each snapshot holds the whole sheet. For the current state, filter to the newest one:
> `WHERE snapshot_file = (SELECT max(snapshot_file) FROM workspace.bronze.sheet_rows)`

## Silver: `transactions`

Built in PySpark by `build_silver()` (`src/analyst_agent/transform/silver_transactions.py`); the rules it uses
live in `rules.py`. One row per money movement, rebuilt nightly from the newest snapshot.

**What the cleaning fixes**

- **Columns:** found by header name, because the layout changes between months.
- **Dates:** day/month swaps and text dates are fixed, then each date is filled down to the rows below it.
- **Rows:** `Total` / `Avg` / `Normal` summary rows are dropped.
- **Money:** each sheet row is split into money in and money out, and every transaction gets a `txn_kind`.
- **Categories:** typos are fixed by majority vote per item, plus overrides in `rules.py`.
- **One-offs:** tuition and hall fees are flagged `is_one_off`. They stay in the table, so the agent can still answer questions about them.
- **Reimbursable:** money I pay for work (club, hall, committee) and the money paid back for it, flagged
  `is_reimbursable`. Past rows (Sep 2025 to Mar 2026, carried over from the Power BI workbook's `Is_Reimbursable`)
  are listed by tab and row number in `rules.py` (`REIMBURSABLE_ROWS`), never by item name, because item names
  contain friends' names and this repo is public. For new ones, type `reimb` in the row's **Note** cell in the sheet.
- **Adjustments:** a `Correction` row, used when the sheet and the bank disagree, becomes `txn_kind = 'adjustment'`.
- **Study terms:** year 1 starts in Aug 2025 (class of 2029). Semester 1 is Aug–Dec, semester 2 is Jan–May.
  Late-July days before semester 1 count as semester 1. Only Singapore spending is tracked.
- **Not read:** THB, `Remaining` and `Daily Expense` are derived in the sheet, so they're skipped.

**Table structure**

| Column | Type | Meaning |
|---|---|---|
| `txn_id` | string | Unique ID (hash of tab, row, direction, item, amount) |
| `txn_date` | date | Cleaned date |
| `item_raw` / `item_clean` | string | As typed / lower case, single spaces |
| `amount_sgd` | double | Always positive |
| `sheet_balance` | double | The sheet's own `Remaining` after this row (null in 8/25, which has none) |
| `direction` | string | `in` or `out` |
| `txn_kind` | string | `expense`, `income`, `funding`, `opening_balance`, `refund`, `adjustment` |
| `category` / `category_raw` | string | Cleaned (expenses only) / as typed |
| `payment_method` | string | Null from Mar 2026 (column removed from the sheet) |
| `note` | string | Note column |
| `is_one_off` | boolean | Tuition or hall fee |
| `is_reimbursable` | boolean | Paid for work and paid back (both legs): listed in `rules.py`, or `reimb` in the Note cell |
| `excluded_in_sheet` | boolean | The sheet's Total formula subtracted this row (for comparison only) |
| `study_year` | int | 1 = Aug 2025 to May 2026, 2 = Jul 2026 to May 2027, … |
| `semester` | int | 1 = Jul/Aug–Dec, 2 = Jan–May |
| `term` | string | `Y1S1`, `Y1S2`, `Y2S1`, … |
| `date_fix` | string | How the date was read, e.g. `serial:swapped` |
| `source_tab` / `source_row` | string / int | The exact sheet row behind each transaction |
| `snapshot_file` / `loaded_at` | string / timestamp | Which snapshot it came from / when it was built |

**Money in, by `txn_kind`:**

| `txn_kind` | What it is | Examples |
|---|---|---|
| `opening_balance` | Money carried over at the start of a tab: the tab's first money-in row, whatever it's called | `Start`, `Monthly Start`, `Monthly Income` at the top |
| `funding` | Money from family: allowance, tuition and hall money (`rules.FUNDING_PATTERN`) | `Mom`, `Monthly income` mid-month, `Tuition fee income` |
| `refund` | Money back: work reimbursements, friends paying back their share | `CNY Reimbursement`, `Mookata THB` |
| `income` | Money to keep (`rules.INCOME_PATTERN`): interest, cashback, small gifts, pay | `Interest earned`, `Cash back` |

**Personal living spend** = my own share of everyday spending: expenses that aren't one-offs or reimbursable,
**minus paybacks** (refunds that aren't work money: friends paying back their share). Cashback and small gifts
are income and don't reduce it. Adjustments are
their own `txn_kind`, so they're already out. Gold stores it per row as `living_amount` (+ purchase, − payback).

**Checks:** data tests run before every write. A missing or out-of-month date, an amount ≤ 0, or a duplicate ID
fails the job, and the previous table is kept. Warnings are printed but don't stop the job: an expense with an
unknown category, a category changed by cleaning, or a date outside any semester (June). Every month's expenses
reconcile with the sheet's own `Total` row.

**Balance check (phase 1 gate):** `silver.balance_check` has one row per month tab. It recomputes the closing
balance from the transactions and compares it with the sheet's `Remaining`. Every gap so far is a sheet formula
error (a row that never subtracts its expense, or skips the row above), listed with its reason in
`rules.KNOWN_BALANCE_DRIFT`. A new or changed gap shows up as `explained = false` and a `balance_unexplained`
warning. Some `Correction` rows exist only to patch these formula errors, so the sheet matched the bank.

**Where the flags came from:** before this pipeline, I cleaned the sheet by hand in `Money Tracker Data.xlsx`
(kept locally, never committed) and linked it to Power BI. Its `Is_Reimbursable`, `Is_Adjustment`, `Year` and
`Semester` columns map to `is_reimbursable`, `txn_kind = 'adjustment'`, `study_year` and `semester` here.

## Tools used

| Tool | What for |
|---|---|
| **Git** | Version control |
| **VS Code** (+ Python and YAML extensions) | Editor |
| **Python 3.12+** and **uv** | Runs the ingest code; `uv.lock` pins exact versions so GitHub installs exactly what was tested |
| **PySpark** | The cleaning logic (`src/analyst_agent/transform/`). Runs on Databricks serverless, and on a local Spark for tests |
| **pytest** + **JDK 21** | Tests the cleaning logic locally and on GitHub before every deploy |
| **GitHub CLI (`gh`)** | Sets secrets and runs workflows from the terminal |
| **Databricks CLI** | Deploys the *bundle* (`databricks.yml` + `databricks/resources/`) and runs jobs |
| **GitHub Actions** | The automation: `deploy.yml` and `ingest.yml` |
| **Google Sheets API** | Reads the sheet (read-only scope) |
| **Databricks Free Edition** | Unity Catalog (catalog `workspace`), Volumes, Delta tables, serverless jobs |

Everything here is free: GitHub Actions is free for public repos, Databricks Free Edition has a daily compute limit but no charges,
and the Google Sheets API has no charge. The Google Cloud project has **no billing account**, so it can't be charged.
If Google ever asks you to enable billing or start a free trial, say no.

## Gold: metrics for the dashboard and the agent

Built by `src/analyst_agent/transform/gold.py` from `silver.transactions`, rebuilt nightly. The dashboard and the
agent read only from gold. Months are **calendar months** of `txn_date`, not sheet tabs: the 8/25 tab starts on
24 Jul, and the sheet's own August total leaves those days out too.

| Table | One row per | What's in it |
|---|---|---|
| `gold.fact_transaction` | money movement | Silver, plus `month`, `is_living_spend`, `is_payback` and `living_amount` |
| `gold.dim_date` | day, 1 Jul 2025 to 31 May 2029 | `study_year`, `semester`, `term`, weekday, and `is_tracked` |
| `gold.daily_living_spend` | tracked day | Living spend, S$0 on days with no purchases (below 0 on a day a payback lands with nothing bought) |
| `gold.monthly_summary` | month with tracked days | Living spend (= purchases − paybacks) and its daily average; one-offs; reimbursable paid and received; adjustments; funding and income received |

**`is_tracked`** is true on days I was in Singapore and logging: between the first and last date of a month tab.
It tells "spent S$0" (tracked) apart from "no data" (in Thailand), so `avg_daily_living_spend` divides by real days.

**Checks:** the three tables must agree on total living spend, and no transaction may fall on an untracked day.
If not, the job fails and the previous gold tables are kept.

**Phase 2 gate: living spend vs the sheet's totals** (29 Oct snapshot). The sheet has no consistent `Normal` row;
each tab's `Total` formula subtracts rows by hand, and it counts purchases, not paybacks. Every monthly gap is
explained: `Correction` rows (the sheet counts them, living spend doesn't); paybacks (living spend nets them,
the sheet doesn't); in 11/25 a `Total` formula that subtracts 7 ordinary meals (stale row numbers copied from
another month); in 1/26 a reimbursable row the sheet kept; in 9/25 a shared meal the sheet left out with no payback
recorded; and in 8/26 the sheet leaves out two shared meals in full, where gold counts my share.

## Dashboard: Money in Singapore

A Databricks **AI/BI dashboard** (Dashboards in the left sidebar), deployed by the bundle like the job. It reads
only from `gold`, on the Serverless Starter Warehouse.

- Headline numbers: living spend and per-day spend for the latest month, per-day spend for the current term
- Living spend per month (by term), purchases by category, per-day spend by term
- Living spend per day: gaps are days in Thailand, not S$0
- Money map (Sankey): spend type (living / tuition & hall / work money) → category

**Where it's defined:** `databricks/dashboards/money.lvdash.json` holds every SQL dataset and chart; `databricks/resources/money.dashboard.yml`
deploys it (catalog and schema are set there, so the SQL uses bare table names). To change it, edit it in the
Databricks UI, then pull your edits back into the repo and commit them:

```powershell
databricks bundle generate dashboard --resource money --force
```

A `git push` without that step redeploys the file in the repo and **overwrites** UI edits.

## Analyst agent (Phase 3, v1)

Ask questions in plain English from the terminal:

```powershell
uv run ask "How much did I spend in March 2026?"
uv run ask --sql "What's my average daily spending this term compared with last term?"   # also prints the SQL
uv run ask --model databricks-gpt-oss-120b "..."                                           # try another model
```

It uses your Databricks CLI login (`~/.databrickscfg`), like the CLI itself.

**How it works:** a hand-written tool-calling loop (`src/analyst_agent/agent/loop.py`). The model never does
arithmetic: it reads the semantic layer, writes SQL, the warehouse computes, and it explains the result.

| Piece | Where | What it does |
|---|---|---|
| Semantic layer | `semantic/money.yml` | Every gold table, column, metric and rule in words, plus example SQL. Edit this first when the agent gets a meaning wrong |
| `list_datasets`, `describe_dataset` | `agent/tools.py` | Hand the model the semantic layer |
| `run_sql` | `agent/tools.py` | Runs the model's SQL on the Serverless Starter Warehouse |
| Model | `agent/loop.py` | A free model hosted by Databricks (default `databricks-qwen35-122b-a10b`), so the data stays in Databricks. Swappable behind one `chat` function |

**Guardrails on `run_sql`** (checked by parsing the SQL with `sqlglot` before it reaches Databricks): exactly one
statement; `SELECT` only; only the 4 gold tables; a `LIMIT 200` added when missing; a 30 s timeout. A rejected
query goes back to the model as an error so it can fix it.

**Model check (Oct 30):** on 4 test questions, Qwen 3.5, GPT-OSS 120B and Llama 4 Maverick got every number right.
Llama 4 broke one rule (said "S$0" for a month with no data); Llama 3.3 70B got the first question wrong.

**Evals:** `evals/golden.yml` has 55 questions in 7 groups, each with a reference SQL query; the expected answer is
computed from gold at eval time, so no real numbers are stored in the repo. `uv run eval` scores the agent,
`uv run eval --genie` scores a Databricks Genie space on the same questions. Results: agent 53/55, Genie with the
semantic layer 52/55, Genie with tables only 31/55.

**Chat page:** `uv run streamlit run app/chat.py` opens a chat on this laptop only (it shows real data).

## Demo dataset (synthetic)

`src/analyst_agent/demo/fake_sheet.py` makes a fake money-tracker workbook from a seed. It copies how my real
sheet *behaves* (purchases per day, three quarters food, busier weekends, regular bills, and the mess: text dates,
swapped day and month, typos, wrong categories, sums typed as formulas, a hand-made Total row) from counts and
shares, and makes up everything else (items, prices, names, dates). `write_sheet.py` puts it in a Google Sheet with
an About tab that says so, and the nightly run takes it through the same pipeline into the `demo_*` schemas. Phase 4
builds the public website on `demo_gold`.

## Repo layout

Rule of thumb: **logic lives in `src/`, notebooks only read → call → write.** That way the logic can be
tested on a laptop, and the notebooks stay short.

```
src/analyst_agent/                   the logic, tested on a laptop
  datasets.py                        real or demo -> schema names (bronze or demo_bronze, ...)
  ingest/pull_sheet.py               Google Sheet -> JSON snapshot in a Volume              (runs on GitHub)
  transform/silver_transactions.py   bronze -> silver cleaning, one function per step       (runs on Databricks)
  transform/gold.py                  silver -> gold tables and metric definitions           (runs on Databricks)
  transform/rules.py                 the business rules: patterns, categories, one-offs. Edit this file first
  agent/loop.py, tools.py, cli.py    the analyst agent: loop + model, guardrails + run_sql, `uv run ask`
  agent/evals.py, genie.py           the eval runner and the Genie baseline
  demo/fake_sheet.py, write_sheet.py the synthetic workbook and the writer that puts it in a Google Sheet
databricks/                          everything Databricks runs or deploys
  notebooks/                         bronze, silver, gold: each one reads -> calls src/ -> tests -> writes
  resources/                         the job (bronze -> silver -> gold, dataset parameter) and the dashboard
  dashboards/money.lvdash.json       the dashboard itself: SQL datasets + chart layout
  setup/                             one-time SQL: the schemas and Volumes (real, then demo)
databricks.yml                       the bundle: what to deploy (no workspace URL, the repo is public)
semantic/money.yml                   the semantic layer: tables, columns, metrics, rules, examples
evals/golden.yml                     55 golden questions with reference SQL
app/chat.py                          the local chat page (Streamlit)
tests/                               pytest: transform, agent, demo, ingest (fake data, no network)
docs/                                the plan, a core file and build log per phase, setup.md
.github/workflows/                   deploy (test, then deploy) + nightly ingest (real, then demo)
.env.example                         template for local secrets
```

Everything is stored in this repo. Databricks only gets a copy: `databricks bundle deploy` uploads
`databricks/notebooks/`, `src/` and the job definitions to your user folder (`.bundle/analyst_agent/dev`). Never
edit them there, the next deploy overwrites them.

## Run it yourself

Setup from scratch, the daily development loop, where every secret lives and troubleshooting:
**[docs/setup.md](docs/setup.md)**.
