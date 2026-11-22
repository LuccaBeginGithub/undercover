# Durable claim reviews

The backend stores claims, work and settlement records through SQLAlchemy Core. The agent runs as a separate service and saves its progress after each step. Start one backend and one agent process for local development.

## Run locally

Use Python 3.12, uv and Node 26. Run these commands from the repository root on macOS or Windows.

```sh
uv sync
npm install
npm run dev
```

Open [the claims queue](http://localhost:5173) or [the API documentation](http://127.0.0.1:8000/docs).

Set `OPENROUTER_API_KEY` in `.env`. The default model is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. Set `MODEL_NAME` to choose another tool-capable OpenRouter model. For Langfuse traces, set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_BASE_URL`. Each claim attempt uses a session named from its claim ID and thread ID.

Set `DATABASE_URL` to the Supabase **session pooler** URI to use the `undercover` schema for claims and checkpoints. With it unset, both services use `undercover.sqlite3`. Set `UNDERCOVER_DB` to choose a different SQLite file. `UNDERCOVER_AGENT` defaults to `http://127.0.0.1:8002`.

## Work the queue

- Use **Process queue** for all waiting claims, **Run trial** for a capped run, or **Start review** on a single claim.
- Follow the ordered to-do list on the queue page. The claim page shows decisions, calculations, references and review activity.
- An approval above the configured limit waits for sign-off. Select an eligible handler and click **Sign off payment**. The claim moves to **In progress** and then **Decided** after the agent records payment and its sign-off details.
- If the agent stops, restart its service. It resumes saved attempts and finishes a stopped queue run using its original cap. An undecided review that fails returns to **Waiting** for a fresh attempt. After two failures the claim is left for a handler.

The CLI uses the same services as the dashboard. With the stack running, use `uv run -m agent --max-claims 5` for a trial or `uv run -m agent --claim CLM-1001` for a named review. Pending work resumes first.

## Reseed and verify

Stop development services before running `npm run seed` for your selected database. The seed command restores the 25 course claims and clears product decisions, payments, sign-offs, activity, queue runs and checkpoints. It checks for active review records. Reseed before each fresh real-model trial and cap it at five claims.

To choose a different SQLite file with `DATABASE_URL` unset, run the following before starting the services.

macOS

```sh
export UNDERCOVER_DB=undercover-trial.sqlite3
npm run dev
```

Windows PowerShell

```powershell
$env:UNDERCOVER_DB = "undercover-trial.sqlite3"
npm run dev
```

`npm run check` runs lint, formatting, type checks, unit tests, coverage and Playwright. Tests use scripted models, temporary SQLite databases and independent services. The test agent listens on port 8003.

## Verification results

The full check passed on macOS with Python 3.12.12 and Node 22.22.2. The Python, dashboard and Playwright suites used SQLite and scripted models. The dev scripts use cross-platform commands. Windows execution remains unverified.

The Supabase trial processed five distinct claims on the default model and left 20 waiting. All five claims were approved. Three claims retried after provider or transport errors and completed on their second attempt. Stopping the agent during CLM-1001 and restarting the stack preserved its thread and first attempt, with one decision and one payment. The original queue run finished. Two Supabase MCP samples during the run showed eight connections for the `postgres` user.

Playwright signed off CLM-1008 and CLM-1003. Both recorded one simulated payment with the selected handler and sign-off time. The Langfuse API returned separate traces from before and after sign-off in the same CLM-1008 session.

The five-second dashboard target is open. CLM-1003 took 11.68 seconds from click to visible payment in the real-model trial. After changing the database reads and dashboard polling, a temporary $2,240 hosted claim took 10.10 seconds from the browser click to displaying the payment, handler and sign-off time. Its stored sign-off and payment timestamps were 5.07 seconds apart. This follow-up exercised the running agent and its Postgres interrupt with a scripted decision.

On November 22, `npm run check` passed all 51 Python tests, five dashboard tests and seven Playwright tests with service credentials disabled.
