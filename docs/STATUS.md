# Claim agent swarm

The backend stores claims, settlement records, run membership and work metrics in SQLAlchemy Core. The agent service runs a dispatcher and a checkpointed claim graph. Start one backend and one agent process for local development.

## Run locally

Run from the repository root on macOS or Windows with Python 3.12, uv and Node 26.

```sh
uv sync
npm install
npm run dev
```

Open [the claims queue](http://localhost:5173) or [the API documentation](http://127.0.0.1:8000/docs).

Set `OPENROUTER_API_KEY` in `.env`. The default is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. Set `MODEL_NAME` for another tool-capable OpenRouter model. Set the Langfuse public key, secret key and base URL to record each claim attempt in a session. Dispatch and evaluation work includes the run ID as a trace tag.

Use the Supabase session pooler URI in `DATABASE_URL` for the `undercover` schema. With `DATABASE_URL` unset, the stack uses `undercover.sqlite3`. Use `UNDERCOVER_DB` to select another SQLite file. The agent service defaults to `http://127.0.0.1:8002` and can be configured through `UNDERCOVER_AGENT`.

## Dispatch and sign-off

Choose 1 to 25 claim agents and click **Start dispatch**. The run panel shows the work in submission order with outcomes, model cost and elapsed and claim working time. After a restart, start a new dispatch to resume eligible claims on their saved threads. Rate limits and timeouts get three tries in the same attempt. Work that exhausts these tries remains in progress. Other failed reviews get a fresh attempt. A second failed review goes to a handler.

Open an approval waiting for sign-off, choose an eligible handler, and click **Sign off payment**. The claim moves to **In progress** until the agent records the simulated payment. The sign-off is saved even if the service is offline.

Use `uv run -m agent CLM-1001` to start or resume one named claim with the services running.

## Scoreboard

Choose the evaluation set or held-out set, the full set or its five tiny claims, then choose concurrency. Open a completed evaluation to see handler and agent outcomes, payouts, misses, reasons, cost and time. Evaluation copies have their own IDs. An approval that needs sign-off is scored on the amount the agent approved.

## Reseed and verify

`npm run seed` restores the 25 waiting queue claims and clears reviews, payments, activity, runs, scores and checkpoints for the selected database. Evaluations use fresh copies each time. Stop development services before reseeding.

`npm run check` runs the Python, TypeScript and Playwright checks. Automated checks use isolated SQLite files and scripted models. The test agent listens on port 8003.

## Verification results

The November 23 hosted trial used an explicit `openai/gpt-6-luna` override. Hosted swarm results for the DeepSeek default are still pending. After one Supabase reseed, the three-agent dispatch began CLM-1001, CLM-1008 and CLM-1011. Each had at least nine checkpoints when the agent was killed. On restart, the dashboard marked the run stopped.

The 25-agent dispatch reused all three thread IDs and began all 25 claims within 4.74 seconds of the first start. The run took 42.69 seconds, compared with 711.14 seconds of aggregate claim work. Each claim exhausted its transient retries and remained in progress. There were no decisions or payments. The first run ended before any claim finished, so this trial could not compare completed claim time at three and 25 agents. The five-second live sign-off target remains open.

The Supabase connector could not refresh its OAuth token. A direct query through the configured session pooler sampled a peak of 10 connections for the `postgres` user during the dispatch, including the verification connection.

The full evaluation at 25 agents and the held-out tiny evaluation at five agents both appeared on the scoreboard. The queue stayed at 25 in-progress claims. Provider rate limits exhausted the retries in both evaluations. The scoreboard applied the referral rule for undecided claims. The resulting accuracy figures measure that fallback.

| Evaluation | Claims | Decision accuracy | Accuracy | Mistake cost | Straight-through rate | Model cost per claim | Time per claim | Run time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Evaluation set, full | 25 | 24% | 24% | $950.00 | 0% | $0.000252 | 31.75 s | 51.26 s |
| Held-out set, tiny | 5 | 20% | 20% | $200.00 | 0% | $0.000662 | 26.50 s | 35.56 s |

The first hosted dispatch traces inherited the dispatcher callback context, so Langfuse could not find the 25-agent dispatch by tag. After separating the contexts, the Langfuse Observations API returned four tagged observations across two independent scripted claim sessions. The real-model tag check remains open.

On macOS, the full offline check passed with 54 Python tests, six dashboard tests and seven Playwright tests. A follow-up Python check passed all 60 tests after adding scoring cases for the payout tolerance and mistake penalties.
