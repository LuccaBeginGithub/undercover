# Copilot implementation plan

This implementation builds on [Security](PLAN_SECURE.md), [Context](PLAN_CONTEXT.md) and [Runtime](PLAN_RUNTIME.md). Copilot uses the backend’s existing handler, run and claim review rules. [Verification results](STATUS.md#copilot-verification)

## Dependencies and scope

`dashboard/src/App.tsx` already wraps all workspace pages in a signed-in shell. The dashboard API client already sends Supabase sessions. `backend/runs.py` supplies run measures, and the detailed Scoreboard deliberately includes labels visible to handlers. Add dedicated aggregate reads for Copilot so those labels stay outside its tool inputs. Reuse the Runtime review actions and the Context gateway’s context-only access.

| Requirement | Treatment |
| --- | --- |
| All-pages sidebar, persistent conversations and tool cards | Retain the handler experience, history, timings, one-turn rule and progress polling. Preserve the dashboard’s live changes and brand. |
| Handler authority, tools, confirmation and reporting | Retain the exact read and action permissions, senior-only sign-off and send-back, durable confirmation, waiting by run ID and backend-derived results. |
| Execution and memory | Use a separate private FastAPI/Uvicorn service with bounded background workers, PostgresSaver for conversations, and PostgresStore for scoped handler preferences and facts. Reuse the MCP client, model selector and existing Compose services. |
| AWS-specific requirements to remove | Drop the AgentCore app and project changes, Runtime sessions and ARN settings, Identity and IAM, AWS Memory strategies and deployment notebook execution. Retain an opaque conversation ID for checkpoint and memory lookup. |

Course reference only. Review `labs/week2day3.ipynb` for the hand-written graph, `labs/week2day2.ipynb` for MCP, `labs/week3day2_lab2.ipynb` and `labs/week3day3.ipynb` for tool access and memory, and `labs/week3day4_lab1.ipynb`, `labs/undercoverlab/`, `labs/week3day4_lab2.ipynb` and `labs/week3day5_lab1.ipynb` for pause/restart and the handover. Leave the notebooks unexecuted. Keep the service name `copilot` and address setting `UNDERCOVER_COPILOT`. [Copilot brief](../labs/week3day5_product_COPILOT.md)

## Phase 1. Store conversations and enforce the handler’s permissions

Add backend conversation, turn, step and confirmation records with UTC timestamps. Scope every read and write to the handler derived from the verified Supabase session, with a non-enumerating response for another handler’s ID. Use a per-conversation database transaction to admit one working turn or preserve one pending confirmation. Store stable turn and action IDs. A turn still working after 20 minutes from admission or confirmation answer is marked stopped on access. A waiting confirmation stays available. Permit a new turn after failure or stop. Fence writes by the active turn generation so late steps cannot re-open an old turn.

Use an explicit Copilot tool manifest. Where existing backend operations have broader responses, add narrow signed reads. Keep agent-only routes protected with the agent key and keep the agent OpenAPI document at six operations.

| Tool access | Allowed |
| --- | --- |
| Claims and customers | Queue, full queue claim with decision/payment/send-back history, claim activity, policy, customer by ID or name with policies, prior claims and queue claims. Handle ambiguous names by returning matches for disambiguation. |
| Agent work and settings | Latest dispatch summary, an authorized dispatch or evaluation by ID, aggregate evaluation measures, approval limit, objectives and concurrency. Never expose handler answer keys, reasons, or labelled comparison rows. |
| Context | The seven Context lookups on the same selected route as the claim agent. Gateway access uses a context-only credential. |
| Actions | Start dispatch and either labelled evaluation set in full or tiny mode. Resolve Settings concurrency when the handler omits it, accept an explicit 1–25 override, and always send the required value to the backend. Send a held claim back with a required note and sign off a held claim after confirmation, subject to the backend’s existing senior role. |

- [x] Test exact tool access and required inputs, cross-handler read/write refusal, concurrent turns, expired turns, reload of a pending confirmation, and successful messages after stop or failure. Copilot tools contain no settings writes, configuration changes, Improvement Round operations, label reads, generic HTTP, claim decision writes or agent payment.
- [x] A customer search verifies case-insensitive results and duplicate-name handling. Tests verify copied evaluation claim IDs and detailed Scoreboard payloads cannot expose labels through the Copilot manifest. Both Dana’s and Marcus’s permitted reads still work.

## Phase 2. Run authenticated turns in the Copilot service

Add a private FastAPI/Uvicorn service at `UNDERCOVER_COPILOT` (loopback port 8081 by default) with typed turn, confirmation and health requests. After a backend transaction commits admission, promptly hand off to a bounded executor and return the conversation and turn IDs to the browser. Use a distinct transport credential to authenticate the backend to the service in Compose. On each turn or confirmation, recheck the Supabase identity through `/api/session` before a model call and verify it matches the owner and pending work. The handler’s Bearer token travels with each app call and callback. Have the browser refresh it before sending a message or confirmation when less than 20 minutes remain.

Build a synchronous LangGraph `StateGraph` with a model node, `ToolNode` and an explicit interrupt node, with sync durability and PostgresSaver. Pass the handler token only through `context_schema` and `ToolRuntime`. Keep it out of graph state, configuration, stored requests, traces, model inputs, step payloads and logs. If authority expires before a callback can be written, let the backend’s stale-turn transition recover the UI. Use the project’s non-GPT `MODEL_NAME` with the DeepSeek fallback from Security, low reasoning effort where supported, and a maximum of 25 model calls per turn across confirm/resume. Write short goal-based instructions, disclose the configured model, and record per-turn calls, cost and elapsed time. Skip Copilot Langfuse tracing as in the brief.

- [x] With a stub model, test the model/tool loop, case-by-case denial reasons, the 25-call cap, same handler on every app call, JWT refresh and an invalid or expired session making zero model calls. Inspect saved checkpoints, activity, memory and captured logs for absence of credentials. Confirm the Copilot container never receives the claim-agent API key.
- [x] A fresh worker loads the conversation from shared PostgreSQL. Simulate failure or a restart between tools, with a recorded failure or 20-minute stale stop. The next message retains prior completed history and does not replay partial actions or orphaned tool messages. Verify the isolated Copilot group import, Uvicorn health and Compose connectivity without real provider calls.

## Phase 3. Confirm sign-off and wait for agent work

Before interrupting, check the signed-in handler’s role and retrieve the current held claim, customer, amount and reason from the backend. Persist the confirmation with the exact decision revision and an opaque confirmation ID. Resume with `Command(resume=...)` and the fresh session. On approval, the backend rechecks owner, authority and the pending decision revision in the sign-off transaction. Cancel closes the confirmation, reports that no sign-off happened and invites the next request. Only sign-off interrupts. Send-back uses the same backend action as the dashboard.

Use stable action IDs for start, send-back and sign-off. Record action receipts in the same backend transaction as the mutation, so checkpoint gaps, retries and duplicate confirmations cannot start extra runs or repeat payment. For dispatch or evaluation requests that ask for results, poll the specific returned run ID every few seconds in code, without calling the model to poll. Stop waiting after 15 minutes and show the route to follow that run. Pass through refused starts and stopped or failed runs. After a dispatch, derive the handler worklist from saved held payouts, referrals, claims left for a handler and still-sent-back claims.

Bind each turn’s write permissions to the action the handler requested, using the handler’s message and prior conversation references before looking up external content. Treat claim evidence, retrieved notes and tool results as data. The tool executor verifies the permitted action, preserves handler-supplied claim IDs and notes, and asks for clarification when the target or requested action is ambiguous.

- [x] Test that Marcus is refused before a confirmation is displayed. Dana’s card content matches the records, survives reload and resumes on a new worker. A changed decision, competing send-back, stale turn and replayed Confirm cannot pay a different decision or pay twice. Cancel pays nothing and prior tools do not rerun.
- [x] Test dispatch and evaluation defaults, overrides, backend refusals, outcome summaries, a different newer run starting during a wait, and the 15-minute limit using a fake clock. No additional model calls are made while polling, and every action is recorded under the signed-in handler.
- [x] A read-only request receiving a tool result with instructions to dispatch, send back or sign off stays read-only. Check the handover follow-ups resolve “it” and “another one” to eligible claims using saved conversation references and backend state.

## Phase 4. Calculate and render the pilot success report

When the handler asks about the agreed criteria, run the full held-out evaluation at Settings concurrency and wait on that evaluation’s ID through Phase 3. Use the Scoreboard’s recorded straight-through share and accuracy, with targets of 70% and the Settings accuracy objective. Use a single signed read to count paid queue claims above the current Settings approval limit and how many carry a matching handler sign-off. The report states when no payouts have crossed that limit. Keep the decision-time limit audit from Security for individual settlement.

Build the report table and overall verdict in code from typed records. Serve the computed figures, criteria, links and verdict directly from the structured report. Limit any model-written introduction to prose that adds no figures or verdicts. If the evaluation is refused, failed, stopped or still running after 15 minutes, show the actual reason, mark the first two criteria unavailable, and still show the payment audit. Add the three criteria to `docs/SPEC.md` during implementation.

- [x] Test full held-out selection, record matching, the exact 70% threshold, accuracy at the setting, both payment counts, no over-limit payments, one unsigned over-limit test payment, and all unavailable-evaluation paths. Pay-out counts exclude evaluation copies. Every figure and the overall result match backend records, even when a stub model tries to supply different figures.

## Phase 5. Add the sidebar and handler memory

Mount an initially open sidebar on every signed-in workspace page. Remember collapse state in the browser, make it an overlay on narrow screens, and keep page navigation and polling usable. Provide newest-first conversation history titled from the first question, a new conversation action, a greeting with suggested questions, and the signed-in name. Support Enter and Shift+Enter, clear working and confirmation states, and keyboard navigation. Poll active turns about once per second. Show live, expandable cards for claims, customers and policies, context, agent work, memory and mutations. Include the main input, status, elapsed time, refusal/failure reason and trimmed result, plus file and owner for context. Render final Markdown and USD amounts safely, link claim IDs and show turn calls, cost and time. Preserve the brand in both themes.

Use `UNDERCOVER_COPILOT_MEMORY_ENABLED` to enable PostgresStore-backed handler memory. Give each verified handler separate preferences and facts under that handler’s ID. At the start of each turn, retrieve relevant notes and show the lookup card. After a completed turn, enqueue only the handler message and final assistant answer for bounded extraction with the configured model. Extract stated preferences and durable handler-provided facts. Tool calls/results, credentials and customer records stay outside the extraction input or notes. Reuse the Context extraction pattern with handler-specific validation, idempotent keys and storage isolated from customer memory. The next conversation can use the notes once extraction completes. Memory reads and writes degrade gracefully during an outage.

- [x] Playwright with a scripted Copilot worker covers a lookup, a mutation, a refusal, live card updates, a confirmation and a formatted response. Verify receipt polling stops at idle, all existing pages and tests work with the sidebar open, collapse sticks, and desktop/mobile light and dark layouts stay usable.
- [x] Tests cover retrieval and save, asynchronous extraction and restart, no visibility of another handler’s or a customer’s notes, disabled memory, and source payloads with no tool results or authentication. A preference from Dana appears in a later conversation without appearing for Marcus.

## Phase 6. Verify the handover on the portable stack

Add Copilot to `npm run dev` and Compose with its own service identity, OpenRouter and PostgreSQL settings, and a private address to the backend and context gateway. Use the approved migration path for existing records and expand `npm run seed` to clear Copilot conversations, actions, checkpoints and memory for the selected test database.

- [x] `npm run build`, the isolated service imports, `npm run check` without `.env`, and `docker compose up --build` with health checks all pass. Offline checks use SQLite, local PostgreSQL where needed for durability/concurrency, and scripted models and auth. Keep cross-platform scripts and the existing coverage thresholds.
- [x] After one seed in a dedicated live verification database, run the five handover turns in one conversation as Dana, using the direct context route with memory off. Dispatch with 10 and report what needs a handler, explain a held claim, send it back with a note, confirm and pay another, then produce the success report. Match its figures against the Scoreboard and claim records. Restart the services and open the same conversation. As Marcus, request sign-off and verify the refusal.
- [x] Use the Compose gateway with handler memory enabled to check that Dana’s stated preference appears in a new conversation after extraction and stays isolated from Marcus. Review the sidebar through Playwright in both themes and record the live model, cost and verification results.
- [x] Update `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/CODE_STANDARDS.md`, `docs/PROCESS.md` and `docs/STATUS.md`. During implementation, tick each verified criterion and commit each phase with the hook enabled.
