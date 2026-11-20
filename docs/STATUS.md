# UnderCover Agent harness

The claims dashboard, FastAPI backend and UnderCover Agent are implemented. The queue agent plans the order, delegates each claim to a fresh claim agent and checks for missed work. SQLite preserves the 25 seeded claims and their decisions, simulated payments, activity and latest run in `undercover.sqlite3` at the repository root. Run one backend process for local development.

## Run locally

Use Python 3.12, uv and Node 26. Run the following from the repository root on macOS or Windows.

```sh
uv sync
npm install
npm run dev
```

Open [the claims queue](http://localhost:5173) or the backend's [API documentation](http://127.0.0.1:8000/docs).

Set `OPENROUTER_API_KEY` in the root `.env`. The default model for queue and named reviews is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. Set `MODEL_NAME` to override it with another OpenRouter model that supports tools. An empty or unset value uses the default. Restart the backend after changing `.env`.

## Work the queue

- Choose **Process queue** to start all waiting claims. For a trial, set **Trial limit** and choose **Run trial**. The limit counts distinct claims, and a retry uses the same slot. Open one waiting claim and choose **Start review** to run it by itself.
- Follow the **Run to-do list** on the queue page. The order, state and final summary are visible after refreshing. Follow a claim link to see its decision, calculation and references. **Review activity** lists the numbered wording and manual sections read.
- A first attempt that ends without a decision returns the claim to **Waiting**. During a queue run the agent can retry it in the same run. After the second failure, use the **Left for a handler** filter to find the claim and read its activity.
- Approvals above $1,000 remain **Waiting for sign-off**. Open the claim, select a signing handler, and choose **Sign off payment** to record the simulated payment.
- **Agent instructions** shows the read-only texts for running the queue and working a claim.

`POST /api/queue-review` starts all waiting claims. `POST /api/queue-review/capped` takes a required body such as `{"max_claims":5}`. `GET /api/queue-review` returns the latest run, its ordered list and summary.

## Reset or run an isolated trial

`uv run -m backend.reset` clears the selected local database's review history, decisions and payments and restores the 25 seed claims. The command refuses to reset an active review. For a real-model trial, select a separate database before resetting and starting the app. Use a new filename if you already have a database at the path below.

macOS

```sh
export UNDERCOVER_DB=undercover-trial.sqlite3
uv run -m backend.reset
npm run dev
```

Windows PowerShell

```powershell
$env:UNDERCOVER_DB = "undercover-trial.sqlite3"
uv run -m backend.reset
npm run dev
```

Use the default model and select **Run trial** with a limit of **5**. The other 20 claims should stay **Waiting**.

The live trial on a freshly seeded database completed all five selected claims on their first attempt. The agent approved four and declined one. Two approvals, for $3,750.00 and $2,240.00, awaited sign-off. All five claims had policy wording and manual sections in their review activity. The other 20 stayed **Waiting** with no review activity.

## Verify

`npm run check` runs lint, formatting, type checks, unit tests, coverage and Playwright browser tests. Automated tests use scripted models and temporary SQLite databases. Playwright starts its own backend on port 8011 and dashboard on port 5181. The local commands use cross-platform entry points. Windows execution remains unverified.

The full check passed on macOS with Python 3.12.12 and Node 22.22.2. It ran 36 Python tests, 5 dashboard tests and 7 browser tests. Python coverage was 98.53% and dashboard statement coverage was 95.27%.
