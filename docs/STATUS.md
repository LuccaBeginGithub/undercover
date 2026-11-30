# UnderCover development status

The backend stores claims, settlement records, execution ownership, run membership, work metrics and handler conversations in SQLAlchemy Core. The private agent service runs a dispatcher and a checkpointed claim graph. A separate Copilot service runs the handler's conversation graph.

## Run locally

Run from the repository root on macOS or Windows with Python 3.12, uv and Node 26.

```sh
uv sync
npm install
npm run dev
```

Configure `VITE_SUPABASE_URL` and `VITE_SUPABASE_PUBLISHABLE_KEY` in `.env` and create the handler accounts in Supabase Auth using the emails in `data/handlers.json`. The project must sign access tokens with asymmetric keys.

Open [the claims queue](http://localhost:5173) or [the API documentation](http://127.0.0.1:8000/docs).

Choose **中文** or **EN** on the sign-in page or in the workspace header. The browser remembers the choice. Navigation, forms, status labels, date displays and Copilot controls use the selected language. Customer evidence, policy wording, saved decision explanations and conversation messages remain in their original language. Copilot's suggested questions use the selected language, and both versions of the pilot report prompt run the same deterministic check.

Set the same random `UNDERCOVER_API_KEY` of at least 32 characters in the backend and agent environments. The agent service requires it to start. The dashboard uses Supabase sign-in for all claim data and handler actions, and the CLI uses the service key for its single-claim request. The backend health check is open.

Set `OPENROUTER_API_KEY` in `.env`. The default is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. Set `MODEL_NAME` in the project’s `.env` to select a tool-capable OpenRouter model. An empty or missing entry uses DeepSeek. Set the Langfuse public key, secret key and base URL to record each claim attempt in a session. Dispatch and evaluation work includes the run ID as a trace tag.

New claim attempts screen all customer-submitted evidence before claim reasoning. The screening call uses the selected non-GPT model with Structured Outputs and counts toward claim cost. Review the result on the claim activity. CLM-1901 is seeded for this check and stays outside both evaluation sets.

The explanation judge defaults to `qwen/qwen3.7-plus` and can be set separately with `UNDERCOVER_JUDGE_MODEL`. Use [the regrading procedure](PROCESS.md#live-improvement-checks) to apply a replacement to saved evaluations.

Use a PostgreSQL or Supabase pooler URI in `DATABASE_URL` for the `undercover` schema. With `DATABASE_URL` unset, the stack uses `undercover.sqlite3`. Set the same `UNDERCOVER_DB` on the backend, agent and Copilot to use another SQLite file. The agent service defaults to `http://127.0.0.1:8002` and can be configured through `UNDERCOVER_AGENT`. Copilot defaults to `http://127.0.0.1:8081` via `UNDERCOVER_COPILOT`. Use a shared `UNDERCOVER_COPILOT_KEY` on the backend and Copilot when using a private network. For a local loopback connection the key is optional.

## Run with Docker Compose

Set the Supabase public build variables, `UNDERCOVER_API_KEY`, `OPENROUTER_API_KEY`, `UNDERCOVER_CONTEXT_KEY`, `UNDERCOVER_GATEWAY_KEY`, `UNDERCOVER_GATEWAY_CONTEXT_KEY` and a distinct random `UNDERCOVER_COPILOT_KEY` in `.env`. With an existing PostgreSQL or Supabase session-pooler `DATABASE_URL`, start the backend, built dashboard, agent, Copilot, gateway and context service.

```sh
docker compose up --build -d --wait
```

For a local PostgreSQL container, set `UNDERCOVER_POSTGRES_PASSWORD` to a random URL-safe password and use the overlay. It selects the local database and stores its records in the `claims-postgres` volume. Supabase still provides handler sign-in.

```sh
docker compose -f compose.yaml -f compose.postgres.yaml up --build -d --wait
```

Open the dashboard at `http://127.0.0.1:8000`. Use `UNDERCOVER_PORT` to select a different host port. Compose prepares the database before starting the services. To run the built dashboard directly on a machine with uv, use `npm run build` and `uv run --env-file .env -m uvicorn backend.main:app`. The API still works without a dashboard build. The filtered agent contract is at `/api/agent/openapi.json`.

To run two worker replicas on the same test database, add `--scale agent=2` to the Compose command. Each worker keeps a separate checkpoint pool of up to four connections.

## Dispatch and sign-off

The claim tools can use the private MCP gateway via `UNDERCOVER_GATEWAY_URL`. The gateway applies its own $1,000 limit on agent payments. A gateway hold is recorded on the claim and a senior handler can release it.

`npm run dev` starts the governance context service at `http://127.0.0.1:8006/mcp`. The claim graph uses that direct URL by default. Compose uses the private gateway and expects three distinct values in `.env` for `UNDERCOVER_CONTEXT_KEY`, `UNDERCOVER_GATEWAY_KEY` and `UNDERCOVER_GATEWAY_CONTEXT_KEY`. Database setup imports the authoritative plans and document versions from `context/`.

Set `UNDERCOVER_CUSTOMER_MEMORY_ENABLED=1` with a PostgreSQL `DATABASE_URL` to enable customer memory. The agent queues a short summary and decision for background extraction and can search notes from the same customer's earlier claims. Evaluation copies and security referrals do not create memory. The application uses saved claim history for repeat-claim checks.

Choose 1 to 25 claim agents in the **Dispatch** card and click **Start dispatch**. The card shows when the run started, its total elapsed time and model cost, followed by the claim table in submission order. Each row shows the status, decision, payout, first start time, work time and model cost for that claim in the dispatch. Use the colored status tiles to filter the claim list, where each row includes the submitted claim summary. After a restart, start a new dispatch to resume eligible claims on their saved threads. Rate limits and timeouts get three tries in the same attempt. Work that exhausts these tries remains in progress. Other failed reviews get a fresh attempt. A second failed review goes to a handler.

The visible queue polls every two seconds during an active dispatch or individual review and stops when the queue is idle. Opening the queue, returning to its browser tab, using **Refresh queue**, or completing a queue action through Copilot triggers a fresh read. After a Copilot send-back, the queue also checks briefly while the worker picks up the claim.

Open an approval waiting for sign-off, sign in as Dana Whitfield, and click **Sign off payment**. The backend records the sign-off and the exact simulated payment together, even when the worker is offline. The claim is immediately **Decided**. During database setup, previously signed unpaid approvals settle once under their original sign-off.

Queue approvals waiting for sign-off pause their claim checkpoint. Sign-off wakes the worker after payment commits. Evaluation copies finish without pausing. When the worker never receives the sign-off notification, the payment remains visible and the claim may be absent from customer memory.

Dana can also send a held decision back with a note. The claim keeps the earlier decision, note, author and time. The worker uses the saved thread for a new review with a fresh model-call allowance. If the notification fails, a dispatch can take the claim in submission order. A live review reservation prevents a second worker from taking the same claim.

The worker exposes its readiness through `GET /ping` and `POST /invocations` with `{"operation":"health"}`. Work requests on the private invocation endpoint use the service key as a Bearer credential. The PostgreSQL connections disable automatically prepared statements and select the application schema inside each transaction.

Dispatch, standalone evaluation and a working improvement round share one execution slot. An improvement round releases it while waiting for a proposal review. Claim resumes have separate reservations and can run alongside the shared work. The worker sends a heartbeat once a minute. After five quiet minutes, the next start marks the old work stopped and records the reason. When a round stops, any active child evaluation stops with it. Restarting a worker leaves work that is still owned intact.

When a start returns a delivery timeout, reload the run or round page to check the saved record. The backend preserves it while the worker's acceptance is uncertain. If a previous dispatch stops, start a new one to recover its unfinished claim checkpoints.

Use `uv run -m agent CLM-1001` to start or resume one named claim with the services running.

## Scoreboard

Choose the evaluation or held-out dataset, a **Claim count** of 25 or 5, and how many claim agents to run at once. The evaluation history groups the saved metrics by accuracy, straight-through rate, grade, cost and time. Open a completed evaluation to see handler and agent outcomes, payouts, misses, reasons, cost and time. Evaluation copies have their own IDs. An approval that needs sign-off is scored on the amount the agent approved.

## Handler Copilot

Open the sidebar on any signed-in page. Use the **New chat** and **Previous chats** icons at the top right to start or reopen a conversation. The browser remembers whether the sidebar is collapsed. Enter sends a message and Shift+Enter starts a new line. Expand a tool card to see the input, result, refusal or source.

Ask what needs a handler, start a dispatch or evaluation, or request the pilot success report. Copilot uses Settings concurrency unless the handler specifies 1–25. The persisted run link is available if Copilot reaches its 15-minute wait limit. A working turn stops after 20 minutes. A pending payment confirmation remains available after reload or restart. Dana can confirm or cancel the displayed payment, or send a held decision back with a note.

Queue questions and follow-ups use the same model and tool loop. **What needs me today?** submits a queue question. Copilot reads the signed-in queue and groups the claim IDs that need attention, with amounts for held payouts. For a follow-up such as **Why were these claims referred?**, the model can batch-read saved referral reasons using claim IDs from the conversation or the question. Its instructions call for one short reason per claim in the handler's language.

Copilot's OpenRouter calls share a connection pool. By default it connects directly with TLS certificate verification. If the connection cannot be established and the operating system has an HTTPS proxy for OpenRouter, it tries that route. If the deployment explicitly sets proxy environment variables such as `HTTPS_PROXY`, Copilot follows those settings and `NO_PROXY`. Transient model errors retry the same input at most twice per step, within the 25-call turn limit. Completed tool steps are preserved and remain available in the conversation if the reply fails.

Set `UNDERCOVER_COPILOT_MEMORY_ENABLED=1` with PostgreSQL to enable background extraction of explicit handler preferences and facts from eligible completed conversations. Notes can appear in a new conversation once extracted. Copilot uses the direct context layer for local development and the context-only gateway credential in Compose.

## Improvement

Use **Improvement** to see versions tried, rounds and recipes. Dana can start or stop a round from the **Rounds** card and approve or reject a proposal next to its diff. The overview refreshes while a round is open. Use the refresh icon to check for work started in another session.

Select a version, round or recipe in its table to expand the saved details. Version rows show held-out accuracy, grade and verdict. Round details show spending, recorded comparisons and proposal reviews. **Configuration** shows the active claim agent version, configured model, reasoning effort and instructions. An Instructions bookmark opens that section directly.

A round records its starting settings and evaluates the current version if it needs a baseline. Configuration and recipe changes require approval. The backend compares a candidate's held-out scores before promoting it. **Scoreboard** shows the explanation judge's grades and cost alongside claim agent measures. Free models run without the judge and cannot start improvement rounds.

Open **Settings** from the account menu. It shows the approval limit, improvement objectives, tolerances, budget, concurrency and model rates. Dana can change platform settings. Any signed-in handler can set this browser's theme.

The dashboard layout was checked in Chromium at 1,512 pixels in light mode and 390 pixels in dark mode. The four evaluation controls line up at 44 pixels high on desktop. The queue fits phone and tablet viewports down to 320 pixels, with wide tables scrolling inside their cards. The browser test reopens a saved Copilot conversation from the history menu after starting a new chat.

In a read-only Supabase sample with warm connections, the overview took 0.59 seconds and three SQL statements. Opening configuration history separately took 8.27 seconds and seven statements. The legacy configuration read took 20.91 seconds and 42 statements in the same sample. The version accuracy, grades and exact round spending matched the previous reads.

`npm run check` passed with 79 Python tests, 13 dashboard tests and nine Playwright tests. The scripted browser round exercised rejection, revision, both approvals, the saved verdict and the configuration diff. The workspace fit at 1,280 pixels in light mode and 390 pixels in dark mode.

## Reseed and verify

`npm run seed` restores the 26 waiting queue claims, including CLM-1901, and restores version 1 of the configuration and recipe for the selected database. It clears reviews, payments, activity, runs, scores, improvement rounds, Copilot conversations and action receipts, checkpoints and product memory. Evaluations use fresh copies each time. Stop development services before reseeding.

`npm run check` runs the Python, TypeScript and Playwright checks. Automated checks use isolated SQLite files and scripted models. The test agent listens on port 8003.

## Verification results

### Security

The built dashboard passed a live Playwright sign-in as Dana and showed the screening referral on CLM-1901. A request to an agent-only route without the key returned 401. The CLI approved CLM-1001, and a 15-agent dispatch finished the remaining 25 claims. CLM-1901 was the only screening referral in the queue. Three payouts were held. Dana signed off CLM-1003 in the browser and the backend recorded its $3,750.00 payment once.

The first completed tiny evaluation flagged one ordinary claim even though its screening reason described normal coverage evidence. The prompt now ties the flag to specifically identified instructions. A repeat with the same seed referred CLM-1901 in a separate screening check and flagged none of the tiny five. The repeated evaluation recorded 100% accuracy on those five. Total recorded spend across the live checks and repeats was $0.080589, including $0.002562 for the explanation judge.

`npm run check` passed in a copy without `.env` with 90 Python tests, 13 dashboard tests, nine Playwright tests and both isolated service imports. Python coverage was 92.97% and dashboard statement coverage was 93.31%. The dashboard built with both file-based and environment-only Supabase public settings.

The Compose check started PostgreSQL, seeded 26 claims, and brought the backend and agent to healthy. A saved claim update survived stopping the services and restarting PostgreSQL. The backend served the static dashboard and API without provider credentials. Both images excluded AWS libraries and each other's code. Docker Desktop's BuildKit registry lookup timed out here, so verification used cached official base images and the Docker classic builder.

### DeepSeek replay

The development agent read `MODEL_NAME` from the project's `.env` and recorded `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. After one reseed, the three-agent dispatch finished CLM-1001 in 30.72 seconds. The agent was killed while CLM-1008 and CLM-1011 had 12 and eight checkpoints, respectively. The restarted service marked the original run stopped.

The 25-agent dispatch started all 24 eligible claims within 4.71 seconds of the first start. It finished in 135.83 seconds with 2,353.67 seconds of aggregate claim work and $0.03506 in model cost. It recorded 13 approvals, five declines and six referrals. Both interrupted claims resumed on their original threads and each received one decision. There were no duplicate decisions or payments. The dispatch ID was `97663c71-3c24-4364-bc14-03fe5d0e918f`.

The 22 claims started fresh at 25 agents averaged 104.86 seconds of work. The only completed three-agent claim took 30.72 seconds, so differences in claim complexity could also affect the comparison. Langfuse showed average tool-node time of 44.24 seconds for fresh claims at 25 agents, compared with 6.07 seconds for the completed three-agent claim. The average model-node time was 47.38 seconds, including 16.16 seconds in OpenRouter calls, compared with 12.92 seconds and 7.51 seconds at three agents. The spans point to time in tool calls and model-node work outside the provider calls under load. They do not directly measure connection wait time.

Playwright measured 4.86 seconds from clicking sign-off to seeing payment for CLM-1003 after the dispatch. During the active dispatch, CLM-1008 took 15.98 seconds, including 5.88 seconds for the sign-off HTTP request. Both showed Dana Whitfield and the saved sign-off time, with one payment each. The five-second target remains open during active dispatch.

Direct read-only SQL sampled a peak of 11 connections for the `postgres` user, including the verification connection. All 24 eligible claims finished. The service logged OpenRouter connection errors during the replay and recovered on retry. The Supabase connector's OAuth metadata discovery failed. The Langfuse Observations API found 748 tagged observations across 29 claim attempt sessions in a sample during the dispatch. A query after completion found sessions for all 24 eligible claims.

Both DeepSeek evaluations appeared on the scoreboard with all measures. The queue stayed at 24 decided and one awaiting sign-off. The held-out comparison page displayed all five copies.

| Evaluation | Claims | Decision accuracy | Accuracy | Mistake cost | Straight-through rate | Model cost per claim | Time per claim | Run time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Evaluation set, full | 25 | 100% | 100% | $0.00 | 76% | $0.001687 | 117.70 s | 156.30 s |
| Held-out set, tiny | 5 | 100% | 100% | $0.00 | 80% | $0.001552 | 36.70 s | 46.34 s |

### Earlier trial

The original swarm trial explicitly used `openai/gpt-6-luna`. Provider rate limits exhausted retries and prevented live decisions in that trial. The DeepSeek replay replaces it as the current verification result.

On macOS, the full offline check passed with 60 Python tests, six dashboard tests and seven Playwright tests. The model test covers a conflicting shell value, an empty or missing setting, and an explicit model in the project file.

### Improve verification

The offline suite passed 75 Python tests, 12 dashboard tests and nine Playwright tests in a temporary copy without an `.env` file. It used scripted models, a local Supabase Auth stand-in, a local Jev stand-in and isolated SQLite. All nine browser tests passed, including sign-in, proposal rejection and approval, recipe approval, settings and theme persistence. The Python suite also covers timeout and grading gaps, version promotion, approval limits and budget cutoff.

Dana and Marcus authenticated against hosted Supabase. After one reseed Dana started the first round through the dashboard, rejected its first proposal and approved the revision. All three baseline evaluations used `deepseek/deepseek-v4.1-flash-1017` from `.env`. Each returned 25 decisions and 25 Jev grades.

| Version 1 baseline | Accuracy | Average grade | Model cost per claim | Time per claim | Total model and judge cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Evaluation set | 96% | 1.7236 | $0.002171 | 362.96 s | $0.055009 |
| Held-out set, first run | 96% | 1.8580 | $0.001605 | 358.05 s | $0.040865 |
| Held-out set, second run | 92% | 1.6584 | $0.001848 | 330.18 s | $0.046936 |

The second held-out run was 4 percentage points lower in accuracy, 0.1996 lower in grade, 15.12% higher in model cost per claim and 7.78% faster per claim. The accuracy difference was within the 10-point noise and tolerance. The grade change exceeded both 0.15 thresholds. Cost moved just beyond 15% noise and stayed within 100% tolerance. Time moved within 15% noise and 25% tolerance.

The live baseline cost $0.142810, including Jev. The baseline evaluations each took about 7.5 to 8.6 minutes wall time. The first candidate scored 100% on the evaluation set, with 25 decisions, 23 graded reasons and an average grade of 1.7322. Langfuse returned the first round's improver session and evaluation observations carrying both the round and run tags. The remaining live checks are tracked in [the Improve plan](PLAN_IMPROVE.md).

Round one completed with the revised claim configuration rolled back and its recipe approved. Version 2 improved average held-out accuracy from 94% to 98% and average grade from 1.7582 to 1.8263. Model cost per claim rose from $0.001727 to $0.002310. Time per claim rose from 344.12 to 618.60 seconds, outside the 25% tolerance. Version 1 stayed current. Round spend was $0.313218. The second round was saved after the browser's first start request timed out and reused version 1's completed baseline.

Dana approved round two's configuration proposal. That round stopped during evaluation setup and recorded $0.001053 of improver cost. It had no candidate evaluation or verdict. Langfuse returned 18 observations in its improver session. The evaluation preflight now reads aggregate costs and retries one transport failure. The scripted suite covers proposal approval through candidate evaluation and recipe approval.

The N=25 dispatch saved four decisions before the backend's four database slots became unavailable. A separate connection could still read Supabase. The local services restarted on the same database with bounded connection and statement times and TCP keepalives. Startup recorded the interrupted dispatch as stopped, and unfinished claims remained eligible to resume.

The resumed N=25 dispatch finished the remaining 21 claims in 145.42 seconds. Across the two dispatch records all 25 claims received decisions. The stopped dispatch cost $0.032288 and the resumed dispatch cost $0.022498.

Supabase issued some tokens one to two seconds ahead of the backend clock. The backend now accepts up to five seconds of skew on the issued-at timestamp and checks expiration strictly. With that fix loaded, the browser verified both hosted sessions. Marcus received 403 on sign-off and settings updates. Dana signed off CLM-1008 and saw its $2,240.00 simulated payment after 9.7 seconds. A direct database read found exactly one payment for the claim. Two other payouts are still held.

Recorded spend was $0.369057 across the two rounds and the interrupted and resumed dispatch. Light and dark dashboard screenshots were reviewed, and the sign-in form fit at 390 and 1440 pixels. These figures are for the initial verification, before round two was resumed.

### Round two recovery and verification

The original LangGraph checkpoint `1f1e808b-598b-65d6-8008-4a6e9eb1c78c` has a pending `run_evaluation` tool call and `ReadTimeout('timed out')`. Langfuse trace `032da8c7ba4fd6f56723525e8810f366` records the error on that tool call after the model response completed. The improver's HTTP client expired while waiting for the local backend's response. The two preceding status reads returned 200, and the round saved no progress or candidate run. That places the failure at the budget preflight before the dispatcher or judge ran. The synchronous tool runs in the agent's background worker, separate from the backend serving its HTTP requests.

The original budget operation rebuilt six scorecards from Supabase. A read-only replay on those records took 30 SQL calls and 7.296 seconds for this part of the preflight. The current aggregation returned the same $0.060369 estimate with three SQL calls in 0.597 seconds. The original trace did not include database spans, so it cannot distinguish a pool wait, network delay or slow query on the backend. Later pool errors occurred during the dispatch and are separate evidence. The backend HTTP timeout stayed at 130 seconds. The improver retries the read-only budget and validation requests once on transport failure and now logs the failing local route.

Dana used the authenticated resume operation on the original round. The operation checks for a saved evaluation read timeout, a technical stop before dispatch, the original active configuration and recipe, and no competing work. It replays the pending tool on the same checkpoint thread and retains the approval and spending history. The existing configuration v1 baseline was reused. Round one was not rerun and the database was not reseeded.

| Round two, configuration v3 | Accuracy | Decision accuracy | Mean claim time | Model cost | Judge grade |
| --- | ---: | ---: | ---: | ---: | --- |
| Evaluation set | 92% | 96% | 261.94 s | $0.042124 | Unavailable |
| Held-out set, first run | 100% | 100% | 233.31 s | $0.039854 | Unavailable |
| Held-out set, second run | 96% | 100% | 243.93 s | $0.046113 | Unavailable |

All three evaluation runs finished on `deepseek/deepseek-v4.1-flash-1017` at low effort. Average held-out accuracy rose from 94% for v1 to 98% for v3. Mean claim time fell from 344.12 to 238.62 seconds. The backend logged `ForbiddenResponseError` (HTTP 403) from OpenRouter's Decisions endpoint, leaving v3 without judge grades. The key metadata endpoint returned 200 and reported available credit. The provider's reason for denying the judge requests is unverified.

Round two saved a `rolled_back` verdict under the brief's missing-grade rule and reached `finished`. Dana approved recipe v3 in the dashboard. Configuration v1 remains active. Round two cost $0.134563 including its initial attempt. Total recorded spend across the two rounds and dispatch attempts was $0.502567. Both rounds' improver spans appeared in their original Langfuse sessions. Samples from all nine evaluation runs carried the corresponding round and run tags.

### Replacement judge verification

Alibaba Qwen3.7 Plus replaced Jev. It matched the expected outcomes on six synthetic rubric checks, including equivalent wording, a wrong policy section and an instruction embedded in an explanation. Qwen then returned 25 valid grades for each saved v1 and v3 evaluation. The grader compared the explanations with the saved handler references. Its agreement with handler-assigned letter grades was unmeasured because the saved labels contain the reference answers.

| Saved evaluation | v1 Qwen grade | v3 Qwen grade |
| --- | ---: | ---: |
| Evaluation set | 2.192 | 2.050 |
| Held-out set, first run | 2.204 | 2.296 |
| Held-out set, second run | 2.062 | 2.276 |
| Held-out mean | 2.133 | 2.286 |

The recheck applied round two's saved objectives, noise and tolerance. With Qwen grades on both sides, the rules would have kept v3. Held-out grade improved by 0.153 against 0.150 noise, and mean claim time fell 30.66% against 15% noise. Held-out accuracy rose from 94% to 98%, and mean claim model cost fell from $0.001727 to $0.001719. The original missing-grade rollback remains the recorded verdict. Supabase snapshots confirmed the original grades, rounds, versions, runs, decisions and payments were preserved. Configuration v1 and recipe v3 remain active.

Qwen regrading cost $0.040993. An earlier DeepSeek V4 Pro pilot cost $0.081280 and is retained alongside the final Qwen results for audit. These totals cover the saved evaluations. The separate synthetic checks also used OpenRouter credits.

Dana signed in against hosted Supabase and opened the first v3 held-out evaluation. The dashboard displayed Qwen3.7 Plus and all 25 letter grades in the light and dark themes.

The full offline suite passed in a temporary copy without an `.env` file. It ran 77 Python tests, 12 dashboard tests and nine Playwright tests against isolated SQLite and local service stand-ins.

### Context verification

Approvals use the matching backend calculation from the active review thread. The claim keeps its saved calculation, wording and manual citations, manual version, UTC decision time, configuration version and any later sign-off. Existing decision records keep their original calculation text and manual version.

The live suite used a single seed in a disposable SQLite database, direct FastMCP calls, real Supabase Auth and `deepseek/deepseek-v4.1-flash-1017` with memory disabled. Dana opened CLM-1005 and CLM-1006 in the built dashboard through Playwright in light and dark themes. Both pages showed tool activity, file provenance and calculation lines. CLM-1001 recorded a $420.00 approval and three calculation lines during dispatch.

| Live check | Result | Recorded model cost |
| --- | --- | ---: |
| CLM-1005 | Approved and paid $243.00 | $0.003396 |
| CLM-1006 | Approved and paid $425.00 | $0.009100 |
| Dispatch at 25 | 21 decided, 3 waiting for sign-off | $0.063187 |
| Tiny evaluation | Five decisions and five Qwen3.7 Plus grades | $0.011260 |
| **Total** | | **$0.086943** |

The totals include $0.006201 for screening and $0.001333 for evaluation judging. The five-claim evaluation was restarted on the same seed after the verification script polled before the run was registered. The separate Compose memory extraction call was outside the claim cost ledger.

In a disposable PostgreSQL Compose project, the gateway refused $1,000.01. With memory enabled, the configured model extracted CLM-1005's note, which CLM-1006 could retrieve. Reopening the store preserved pending extraction, replay kept one copy of the note, and pilot reset cleared only the product's memory. The browser suite also exercises the gateway hold and senior sign-off.

The tracing test verifies claim session IDs, run tags and operation without Langfuse credentials. Langfuse v2 returned the expected session and run tag for a live evaluation. The individual and dispatch samples were unavailable in the hosted records.

The gateway reuses separate HTTP connections to the backend and FastMCP services. After a local dispatch test timed out, the suite passed with connection reuse in a temporary copy without an `.env` file. It ran 110 Python tests, 13 dashboard tests, four isolated service import checks and nine Playwright tests.

### Runtime verification

Playwright used the built dashboard, Dana's existing hosted Supabase Auth account and one seed in a disposable SQLite database. The agent used direct FastMCP calls and `deepseek/deepseek-v4.1-flash-1017` with customer memory disabled. The live Chromium session used a local certificate override after its first sign-in request failed. The HTTPS Auth preflight and the backend's verification of Dana's token succeeded.

| Live check | Result | Recorded cost |
| --- | --- | ---: |
| Dispatch at 25 | 26 claims in 104.10 s, including 15 approvals, five declines and six referrals. A competing evaluation returned 409. | $0.086331 |
| Send-back | CLM-1003 kept Dana's note and the previous decision. The revised $3,750.00 approval awaited sign-off. | $0.002444 |
| Sign-off | CLM-1008 recorded Dana's $2,240.00 simulated payment. | $0.00 |
| Tiny evaluation | Five results at 100% decision and payout accuracy. Qwen3.7 Plus graded all five. | $0.013262 |
| **Total** | Includes $0.005793 of screening and $0.001074 of explanation judging. | **$0.102037** |

In a disposable PostgreSQL Compose project with two worker replicas, one worker was killed after saving nine checkpoints. The test moved its receipt timestamp past the five-minute cutoff. The other worker resumed CLM-1001 on the same thread and recorded one decision and one $420.00 simulated payment. The original dispatch showed “The agent stopped answering.” The surviving worker returned `{"healthy":true}` to the invocation health check.

`npm run check` passed from a copy without `.env`. It ran 136 Python tests, 13 dashboard tests, four isolated service imports and 10 Playwright tests. The separate Runtime integration suite passed 22 cases split between SQLite and PostgreSQL. Direct PostgreSQL and PgBouncer in transaction mode each saved and reloaded 20 checkpoints with the expected schema and zero prepared statements.

### Copilot verification

The backend stores per-handler conversations, serializes turn admission and expires abandoned working turns. Signed Copilot reads cover queue records and aggregate evaluation results.

The private Copilot worker verifies the handler session, runs a checkpointed model and tool loop and records usage and tool cards. The browser action client can renew a short-lived session before sending a turn.

Copilot starts and follows the exact Runtime run requested by the handler. It saves sign-off confirmations with the held decision revision and checks that revision again before paying. Send-back uses the same settlement rules as the claim page.

The success criteria report uses the full held-out run, the Settings accuracy objective and an audit of signed queue payments. It reports the payment audit even when the evaluation cannot supply scores.

A Playwright run with scripted services verified live lookup cards, Markdown and claim links, send-back, refusal, confirmation after reload and collapse persistence. Browser checks covered the desktop light and narrow dark layouts. Unit tests cover durable memory extraction, handler and customer namespace isolation, and filtering of sensitive fields.

The live handover used the built dashboard, a dedicated SQLite database seeded once, hosted Supabase test accounts and `deepseek/deepseek-v4.1-flash-1017` with direct context and memory off. Playwright accepted the environment's TLS certificate for this browser run. The backend verified the Supabase sessions. Dana dispatched all 26 claims at a concurrency of 10. Three payouts were held. In the same conversation she asked about CLM-1003, sent it back with a note and confirmed CLM-1008's $2,240.00 simulated payment. The backend recorded one payment. The conversation reopened with all five turns after restarting the services. Marcus's sign-off request was refused before a card appeared.

The full held-out report matched the saved Scoreboard and payment audit. Straight-through was 80% against 70%, accuracy was 96% against the configured 60%, and the one queue payment above $1,000 had its matching sign-off. Reported costs were $0.069651 for the dispatch, $0.060363 for the evaluation claim model, $0.000603 for Qwen judging and $0.000629 for Copilot's handover turns. Some provider replies lacked cost metadata.

The PostgreSQL Compose stack reached healthy on all six long-running services. In the gateway run, Dana's answer-format preference appeared in her new conversation after restarting Copilot. Marcus received no matching notes and could not open Dana's conversation. The glossary card showed the gateway tool name, source file and owner. Copilot received the context-only gateway credential. The four Compose turns reported $0.000290 in model cost. The background memory extraction cost was unmeasured.

A separate Compose run used local Auth and an empty provider key. A worker saved the held-payment confirmation in PostgreSQL. After restarting Copilot, Dana opened the same confirmation, approved it and saw exactly one $1,420.00 simulated payment with zero model calls. A repeated confirmation got 409. Reseeding cleared conversations, action receipts, checkpoints and handler memory. Both test projects used disposable PostgreSQL volumes.

Dana's queue question and Chinese referral follow-up both encountered OpenRouter connection errors after completing their tool reads. A temporary development build verified the saved worklist and all six referral reasons directly. The current implementation sends both questions through the model and uses the same signed reads, including the batch referral option. Tests verify model calls for both turns, delivery of the prior worklist and saved reasons to the model, and exclusion of evaluation copies from the batch read.

On the development Mac, the default HTTP client picked up the system proxy without a proxy variable in the worker environment. A probe through that route reproduced a TLS connection closing early. The same OpenRouter gateway responded on the verified direct route. A later fresh-connection sample returned HTTP 200 on all eight attempts per route, consistent with an intermittent failure. After restarting with the new transport, Dana completed three open-ended Copilot turns in one conversation using the configured DeepSeek model. The two questions requiring policy and manual lookups completed their tool calls and generated answers. All eight model calls finished across the three turns at a recorded model cost of $0.001279. Transport tests cover failover on connection errors, explicit proxy settings, bypass and client shutdown.

`npm run build` passed. `npm run check` ran from a copy without `.env` using local Auth and scripted models. It passed 168 Python tests, 18 dashboard tests, five isolated service imports and 11 Playwright tests. Python coverage was 92.07% and dashboard statement coverage was 83.19%. The 11 optional Runtime PostgreSQL cases were skipped in this check. The separate Compose runs verified Copilot persistence and recovery on PostgreSQL.
