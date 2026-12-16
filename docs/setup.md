# Setup, daily loop and troubleshooting

Everything needed to run this project from scratch, work on it day to day, and fix the usual problems. The visitor's overview is the [README](../README.md); the plan and the per-phase build logs are next to this file.

## Setup from scratch (one time, about 2–3 hours)

### 1. Install tools

```powershell
winget install Git.Git
winget install Microsoft.VisualStudioCode
winget install Python.Python.3.12
winget install astral-sh.uv
winget install GitHub.cli
winget install Databricks.DatabricksCLI
```

Close and reopen PowerShell **and fully quit VS Code** afterwards, or new commands show *"not recognized"*.
Quick fix in an open terminal:

```powershell
$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
```

Local tests run Spark, which needs a **JDK 17 or 21** (see `tests/conftest.py`).

Then set your Git identity. Use your GitHub **noreply** address so your real email stays out of a public repo
(GitHub → Settings → Emails → *Keep my email addresses private* shows it):

```powershell
git config --global user.name "<name>"
git config --global user.email "<id>+<username>@users.noreply.github.com"
```

### 2. Databricks workspace

1. **Catalog** (left sidebar): check that the catalog is called `workspace`. If not, change `default:` in `databricks.yml` and `USE CATALOG` in the SQL files.
2. **SQL Editor**: paste `databricks/setup/01_create_schemas.sql` and **Run all**. This creates the `bronze` / `silver` / `gold` schemas and the `bronze.raw` Volume.
3. For the public demo, do the same with `databricks/setup/02_create_demo_schemas.sql` (`demo_bronze` / `demo_silver` / `demo_gold` and the `demo_bronze.raw` Volume).
4. **Avatar → Settings → Developer → Access tokens → Generate new token** (90 days). Copy the `dapi…` value: it's shown only once.
   Set a calendar reminder for day 85 to renew it.

### 3. Repo and Python environment

```powershell
gh repo clone tthymept/Analyst-Agent
cd Analyst-Agent
uv sync                                                    # creates .venv from uv.lock
uv run python -c "import analyst_agent.ingest.pull_sheet; print('ok')"
code .
```

In VS Code: **Ctrl+Shift+P → Python: Select Interpreter → `.venv`**.
In the GitHub repo: **Settings → Code security → turn on Secret scanning and Push protection**.

### 4. Connect the Databricks CLI

```powershell
databricks configure --host https://<workspace>.cloud.databricks.com --token
# paste the dapi... token (nothing shows while you paste, that's normal). Saved to ~/.databrickscfg, outside the repo.

databricks current-user me          # prints your email: login works
databricks bundle validate          # "Validation OK!"
databricks bundle deploy               # creates the job "[dev <you>] sheet_pipeline" and the dashboard
databricks bundle run sheet_pipeline   # bronze, then silver, then gold
```

### 5. Google service account

1. Make sure the sheet is a **native Google Sheet**, with no grey `.XLSX` badge. If it has one: **File → Save as Google Sheets**.
2. Copy the **sheet ID** from the URL: `docs.google.com/spreadsheets/d/<SHEET_ID>/edit`.
3. [console.cloud.google.com](https://console.cloud.google.com) → **New project** (no billing needed).
4. **APIs & Services → Library → Google Sheets API → Enable**.
5. **IAM & Admin → Service Accounts → Create** (`sheet-reader`, skip the optional steps). Copy its email.
6. Open it → **Keys → Add key → JSON**. A key file downloads, **once**: Google never shows it again. Treat it like a password.
7. In the sheet: **Share** → paste the service-account email → **Viewer** → untick Notify → Share.

### 6. GitHub secrets and the first run

Run **one line at a time**. A long pasted line can wrap and break.

```powershell
gh auth login
gh secret set DATABRICKS_HOST       # paste https://<workspace>.cloud.databricks.com
gh secret set DATABRICKS_TOKEN      # paste the dapi... token
gh secret set SHEET_ID              # paste the sheet ID
$key = Get-Content "$HOME\Downloads\<your-real-key-file-name>.json" -Raw
$key | gh secret set GOOGLE_SA_JSON
Remove-Variable key
gh secret list                      # should show all 4 names (5 with the demo, below)
```

Then move the key file somewhere safe outside the repo (you need it again for the demo sheet), or delete it.

```powershell
gh workflow run deploy
gh run watch
gh workflow run ingest
gh run watch
```

Check in the Databricks SQL Editor:

```sql
SELECT tab, count(*) AS rows, count(DISTINCT snapshot_file) AS snapshots
FROM workspace.bronze.sheet_rows
GROUP BY tab ORDER BY tab;
```

You should see one row per month tab plus `EMPTY` and `EMPTY2`. Run `ingest` again: each tab should then show 2 snapshots and no duplicates.

### 7. The demo sheet (synthetic data, for the public demo)

1. In Google Drive, create a blank Google Sheet named `Demo money tracker (synthetic)` and share it as **Editor** with the service account.
2. Put its id in `.env` as `DEMO_SHEET_ID` (see `.env.example`), then fill it from your laptop:

   ```powershell
   $env:GOOGLE_SA_JSON = Get-Content "<path-to-the-key-file>.json" -Raw
   uv run python -m analyst_agent.demo.write_sheet --seed 7
   ```

   Expect `Wrote 17 tabs` and `Read back: every tab, value and formula matches the generator`.
3. `gh secret set DEMO_SHEET_ID` (paste the id). The nightly `ingest` then also builds `demo_bronze` → `demo_silver` → `demo_gold`.

## Daily development loop

1. Edit in VS Code. For cleaning changes, start with `src/analyst_agent/transform/rules.py`.
2. Test locally: `uv run pytest` (about 1.5 min; needs a JDK 17 or 21).
3. Test on Databricks: `databricks bundle deploy`, then `databricks bundle run sheet_pipeline` (add `--params dataset=demo` for the demo).
4. When it works: `git add`, `git commit`, `git push`. GitHub runs the tests again, then deploys the same thing.
5. The tables pick up the new code at 02:00 SGT. To rebuild now: `gh workflow run ingest`, then `gh run watch`.

To run the sheet puller locally, copy `.env.example` to `.env`, fill it in, and run `uv run ingest-sheet` (or `uv run ingest-sheet --dataset demo`).

Other commands:

```powershell
uv run ask "How much did I spend in March 2026?"   # the analyst agent (add --sql to see its queries)
uv run eval                                        # score the agent on evals/golden.yml (~6 min; --only q01,q05)
uv run eval --genie                                # score the Genie space the same way (~20 min, paced)
uv run streamlit run app/chat.py                   # the chat page, on this laptop only (real data)
```

After editing the dashboard in the Databricks UI, pull the edits back into the repo before pushing, or the push overwrites them:

```powershell
databricks bundle generate dashboard --resource money --force
```

## Where every secret lives

No data and no credentials are in this repo. `.gitignore` blocks `.env`, key files, `.xlsx`, `.csv`, `data/`, `private/` and `*.private.*`.

| Secret | Lives in | Used by | Renew |
|---|---|---|---|
| Databricks token | `~/.databrickscfg` + GitHub Secret `DATABRICKS_TOKEN` | CLI, both workflows | Every 90 days (update **both** places) |
| Google service-account key | GitHub Secret `GOOGLE_SA_JSON`; a key file kept outside the repo for the demo writer | `ingest`, `write_sheet` | If leaked, or yearly |
| Sheet ID | GitHub Secret `SHEET_ID` | `ingest` | If you switch sheets |
| Demo sheet ID | GitHub Secret `DEMO_SHEET_ID` + `.env` | `ingest`, `write_sheet` | If you switch sheets |
| Workspace URL | `~/.databrickscfg` + GitHub Secret `DATABRICKS_HOST` | Everything | Never |

Workflow logs are public on a public repo, so the code prints only counts, never amounts.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `databricks` / `gh` *is not recognized* | The terminal predates the install. Reload PATH (step 1) or fully restart VS Code |
| `Illegal characters in path` with `<key-file>` | `<...>` is a placeholder. Replace it with the real file name |
| `must pass name argument` | The line wrapped when pasted. Run it as two shorter lines |
| A secret set after an error may be **empty** | Set it again; `gh secret list` only shows names, not values |
| `403 The caller does not have permission` | Share the sheet with the exact `…iam.gserviceaccount.com` email (Viewer for the real sheet, Editor for the demo) |
| `This operation is not supported for this document` | The file is an .xlsx in Drive. **File → Save as Google Sheets** |
| `Google Sheets API has not been used in project` | Enable the API, wait 2 minutes, retry |
| Lost the service-account key file | It can't be downloaded again. Create a new key (the old one keeps working) |
| `Invalid access token` / 401 | Token expired or has a stray space. Make a new one and update both places |
| `Volume ... does not exist` | Run `databricks/setup/01_create_schemas.sql` (or `02_create_demo_schemas.sql` for the demo) |
| Compute quota exceeded, or "Triggering new runs … disabled temporarily" | Free Edition limit or an account-wide block. Wait; it has lifted by itself both times so far |
| `bundle run` says the job isn't found | Run `databricks bundle deploy` first |
