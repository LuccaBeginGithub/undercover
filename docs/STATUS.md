# Claims pilot

Harness development is in progress. Claim reviews now read numbered wording and
manual sections, log each read, and save references and calculations on new
decisions. The default OpenRouter model uses low reasoning effort.
Queue runs now store an ordered to-do list in SQLite. The capped start API
accepts a positive whole number and counts each claim once.
The queue agent now chooses the order and starts a fresh claim agent for each
item through the backend.
Queue runs retry an undecided claim once, leave a second failure for a handler,
and check the remaining work before finishing.

The handler dashboard, FastAPI backend and UnderCover Agent are implemented. SQLite seeds the 25 queue claims on first startup and preserves evidence, decisions, activity and simulated payments in `undercover.sqlite3` at the repository root. Run a single backend process for the pilot.

## Run locally

Use Python 3.12, uv and Node 26. From the repository root on macOS or Windows, run the following commands.

```sh
uv sync
npm install
npm run dev
```

Open [the claims queue](http://localhost:5173). The backend serves [API documentation](http://127.0.0.1:8000/docs).

### Configure the agent model

Set `OPENROUTER_API_KEY` in the repository-root `.env`. The pilot uses `deepseek/deepseek-v4.1-flash-1017` by default for both queue processing and single-claim reviews. To choose a different OpenRouter model with tool support, set `MODEL_NAME` in the same file. For example, the following setting selects OpenRouter's free model router.

```dotenv
MODEL_NAME=openrouter/free
```

An unset or empty `MODEL_NAME` uses the default. Restart the backend after editing `.env`. The default is defined in [agent/main.py](../agent/main.py).

## Process the queue

1. Choose **Process queue** to start every waiting claim in queue order. The button and status counts update as claims finish. You can refresh the page or open a claim while the queue runs.
2. Check the **Decision**, **Payout** and **Status** columns in the queue. Payout shows the recorded amount, including approvals awaiting sign-off. Open a claim for its explanation and cited policy section. A decline or referral closes the review with zero payout. An approval up to and including $1,000.00 can be paid immediately.
3. For a claim **Waiting for sign-off**, review the proposed amount, select a signing handler and choose **Sign off payment**. The backend records the handler and one simulated payment and marks the claim **Decided**.
4. For a failed review, open the claim to check its activity. Choose **Process queue** to retry waiting claims once the current run finishes. To review a single waiting claim, open it and choose **Start review**.

For new reviews, **Review activity** records the requested model, any different model reported by the provider, the policy ID and plan read, and the policy wording version retrieved. Earlier activity entries may have less detail.

## Reset the local queue

Run this from the repository root once reviews have finished.

```sh
uv run -m backend.reset
```

The command clears saved decisions, simulated payments, review activity and queue history from the pilot database and restores all 25 seed claims to **Waiting**. It uses the same database path as the backend, including `UNDERCOVER_DB` if set. The dashboard picks up the reset on refresh, then **Process queue** can start all claims again.

## Queue review API

`POST /api/queue-review` starts the waiting claims in queue order. `GET /api/queue-review` reports the latest run and counts claims that need retry.

## Verify

Run `npm run check` for lint, formatting, types, unit tests, coverage and Playwright. The Python and browser tests use scripted models and temporary SQLite databases. Playwright starts its own backend on port 8011 and dashboard on 5181, so the development queue can remain open.

The full check passed on macOS with Python 3.12 and Node 26. The commands use cross-platform entry points. Windows execution remains unverified.

The verified suite includes 23 Python tests, 4 dashboard component tests and 6 browser tests. Coverage was 99.44% for Python and 96.24% for TypeScript statements. Tests cover the database reset, queue progress and review activity after refresh, decision badges, payouts, and sign-off for approvals over $1,000. Browser checks also covered keyboard navigation and light and dark mode. Model accuracy against the handlers' decisions is reserved for the evaluation build.
