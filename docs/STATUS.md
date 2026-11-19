# Claims pilot

The handler dashboard, FastAPI backend and UnderCover Agent are implemented. SQLite seeds the 25 queue claims on first startup and preserves evidence, decisions, activity and simulated payments in `undercover.sqlite3` at the repository root. Run a single backend process for the pilot.

## Run locally

Use Python 3.12, uv and Node 26. From the repository root on macOS or Windows, run the following commands.

```sh
uv sync
npm install
npm run dev
```

Open [the claims queue](http://localhost:5173). The backend serves [API documentation](http://127.0.0.1:8000/docs). To run the live agent, set `OPENROUTER_API_KEY` in the root `.env` before starting the backend. It defaults to `openai/gpt-6-luna` with low reasoning effort. Set `MODEL_NAME` in the same file to choose another OpenRouter model with tool support, such as `openrouter/free`.

## Review a claim

1. Open a waiting claim and choose **Start review**. The activity list updates as the agent reads the evidence and policy wording and records its decision.
2. Review the outcome, explanation and policy section. A decline or referral closes the review with zero payout. An approval up to and including $1,000.00 can be paid immediately.
3. For a claim **Waiting for sign-off**, review the proposed amount, select a signing handler and choose **Sign off payment**. The backend records the handler and one simulated payment and marks the claim **Decided**.
4. Open **Agent instructions** in the navigation to read the instructions in use. If a review fails before saving a decision, the activity explains the interruption and **Start review** becomes available again.

## Queue review API

`POST /api/queue-review` starts the waiting claims in queue order. `GET /api/queue-review` reports the latest run and counts claims that need retry.

## Verify

Run `npm run check` for lint, formatting, types, unit tests, coverage and Playwright. The Python and browser tests use scripted models and temporary SQLite databases. Playwright starts its own backend on port 8011 and dashboard on 5181, so the development queue can remain open.

The full check passed on macOS with Python 3.12 and Node 26. The commands use cross-platform entry points. Windows execution remains unverified.

The verified suite includes 18 Python tests, 3 dashboard component tests and 5 browser tests. Coverage was 99.63% for Python and 96.39% for TypeScript statements. Browser checks also covered keyboard navigation, light and dark mode, a live activity update and the result of sign-off after refresh. Model accuracy against the handlers' decisions is reserved for the evaluation build.
