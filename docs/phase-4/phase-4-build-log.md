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

## Concepts

- **Least privilege:** give each credential only what its job needs. The public site's job is asking the model, so its token can do nothing else; if it leaks, that's all it can do.
- **Token scopes:** the list of API areas a Databricks token may call (`sql`, `jobs`, `model-serving-inference`, …). A call outside them is refused before it runs.
- **Auto-scoping:** Databricks watched which APIs my token used for 30 days, then limited it to those. Why it can't list apps now.
- **Proving a negative:** to show a token *can't* do something, try it and check the refusal is about permission, not an unrelated error.
- **Databricks Apps:** a web app hosted inside the workspace, behind the Databricks login, with its own identity (a *service principal*). Free Edition: up to 3, each stops after 24 h.
