# Claim agent swarm and scoreboard

This plan follows the [swarm brief](SWARM.md). It builds on the durable claim graph and keeps each claim's checkpoint thread independent so held approvals can wait across dispatches.

**Course sidenote.** Read [Week 2 Day 4](../labs/week2day4.ipynb) and build the dispatcher in the same style as the lab. Where the lab and brief differ, follow the brief.

## Phase 1. Record model cost and claim working time

Use DeepSeek V4.1 Flash (`deepseek/deepseek-v4.1-flash-1017`) at low reasoning effort as the default. Record OpenRouter's reported token usage and cost for every model reply through a backend operation. Associate records with the current dispatch or evaluation when present, and preserve failed attempts. Measure claim work time from execution start to finish, excluding sign-off waits. Add run tags to Langfuse metadata while keeping each claim's existing session.

- [x] Stub model responses verify reported cost and token usage are recorded with claim, attempt and optional run ID. Missing provider usage is handled explicitly.
- [x] Tests verify elapsed working time excludes time spent waiting for sign-off, and failed attempts remain included in their run totals.
- [x] Tracing tests verify each claim retains its session and receives the dispatch or evaluation tag. Model configuration tests verify the specified default and override.
- [x] `npm run check:python` passes without service credentials.

## Phase 2. Replace the queue agent with a durable dispatcher

Add `agent/dispatcher.py` as a model-free LangGraph dispatcher. It lists in-progress work and waiting claims ordered by submission date, then fans out one `Send` per claim with concurrency N. Each worker calls one harness function that starts or resumes that claim's existing independent thread. Skip claims already being resumed after sign-off. Apply the specified retry policy for rate limits and timeouts, preserve checkpointed attempts when retries exhaust, retry other failed claims once in the same dispatch, and allow one claim's failure to leave the rest running. Retain replay-safe settlement. Remove the queue agent, its middleware, queue instructions, to-do list persistence and related end-to-end test. Keep `uv run -m agent CLM-1001` for one claim.

- [x] Stub tests hold multiple workers and prove active claims never exceed N, while claims start oldest first.
- [x] A rate-limit or timeout resumes the same attempt from its checkpoint, records one decision, and leaves exhausted work in progress for the next dispatch without stopping other workers.
- [x] A non-retryable failure gets one fresh attempt in the same dispatch; after two failures it is left for a handler. Other claims continue and no decision or payment is duplicated.
- [x] A second dispatch start while one is running is refused. Work already being resumed after sign-off is not started twice.
- [x] Tests verify dispatch summaries are computed from saved claim records and cost/time totals include failed attempts.
- [x] Tests verify per-claim checkpoint savers can run concurrently without sharing the checkpointer lock. Process connection pools stay at four or fewer and wait for available connections.
- [x] `uv run -m agent CLM-1001` still starts or resumes one named claim. The old queue-agent entry point, queue instructions, to-do table and its tests are removed. `npm run check:python` passes.

## Phase 3. Start and follow dispatches from the dashboard

Route dashboard dispatch starts through the backend to the agent service, passing N without writing a run first. The service rejects a concurrent dispatch or evaluation with 409, otherwise creates a persisted run and starts it in the background. At service startup, mark previously running dispatches and evaluations as stopped. Replace the to-do panel with the run's claims and statuses. Show a record-derived completion summary for approvals, declines, referrals, payouts waiting for sign-off, handler cases and work still in progress. Show a useful service-unavailable response when the agent service cannot be reached. Provide a concurrency selector from 1 to 25 that defaults to 3.

- [x] API and service tests verify N and run kind pass through, a start responds immediately, one active run is allowed, unavailable service yields a clear response, and stale running records become stopped at startup.
- [x] Component tests cover N validation, active-run state, per-claim status and record-derived summary categories.
- [x] Playwright starts a dispatch and verifies the stand-in service receives N. The queue panel shows the claims and their current states.
- [x] `npm run check:ts` and `npm run e2e` pass with the scripted service on port 8003.

## Phase 4. Evaluate isolated copies of claims

Seed the evaluation answer keys and held-out claims into dedicated tables that claim operations cannot read. Offer both labelled sets in full or as their five `tiny` claims. Create copies with new IDs and matching IDs in their records. Run copies through the same dispatcher and claim agent, recording set, N, model, reasoning effort, per-claim outcome, payout, reason, cost and time. Keep copies out of the queue and dispatch recovery. Treat an approval waiting for sign-off as complete for the evaluation, clear its progress, and disable sign-off on its claim page. Mark an interrupted evaluation stopped. Keep answer-key access in backend scoring only.

- [x] Tests verify copies use distinct IDs and remain outside the production queue and dispatch recovery. The queue's claims and counts are identical before and after evaluation.
- [x] A held approval counts as complete, retains its decision and payout, clears its saved progress, and cannot be signed off.
- [x] A stopped evaluation is shown as stopped. Tests verify saved evaluation configuration and per-claim results.
- [x] Security tests verify `get_claim` on a copy contains no handler decision and the agent service never reads answer-key tables.
- [x] Hand-worked fixtures verify decision accuracy, payout accuracy, mistake cost, straight-through rate, cost per claim, time per claim and total elapsed time.
- [x] `npm run check:python` passes with stub models and isolated SQLite.

## Phase 5. Build the scoreboard

Add the Scoreboard page with evaluations newest first and all measures from the brief. Each evaluation opens to its claims and shows the handler's decision and payout beside the agent's. Make misses easy to find and link each copy to its claim page. Hide sign-off controls for evaluation copies. Present stopped evaluations as stopped and include recorded set, concurrency, model and reasoning effort.

- [x] API tests verify evaluation listing order, stored metadata, calculations and stopped state.
- [x] Playwright starts an evaluation through the dashboard stand-in with N and set, then opens a completed fixture evaluation and verifies its claims, comparisons, highlighted misses and links.
- [x] Queue state remains unchanged through the evaluation UI flow. `npm run check:ts` and `npm run e2e` pass.

## Phase 6. Update product guidance and verify live runs

Update `docs/SPEC.md` queue and visibility sections while preserving Rules. Update `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md` rules 10 and 13, and `docs/STATUS.md`. Keep Windows commands portable. Replace the earlier five-claim real-model trial with the dispatch and evaluation runs below.

- [x] With service credentials unset, `npm run check` exits 0. Coverage remains at or above current thresholds and Playwright uses isolated scripted services.
- [ ] After one Supabase reseed, start a dispatch at N=3, stop and restart the agent service, then start at N=25. Verify previously started claims resume with the same attempts, remaining claims start concurrently, and no claim duplicates a decision or payment.
- [ ] Confirm sign-off payments display within five seconds. Compare per-claim start times and durations at both concurrency levels and report any slowdown and its cause.
- [ ] During the dispatch, sample Supabase `pg_stat_activity` for `usename='postgres'` and verify no more than 12 connections. Verify no claim fails from connection exhaustion while each process stays capped at four.
- [x] Run the full evaluation set at N=25 and the five-claim held-out `tiny` set at N=5. Verify both appear on the scoreboard and queue counts remain unchanged.
- [ ] Query Langfuse and verify claims from the N=25 dispatch share its run tag while retaining separate claim sessions.
- [ ] Update `docs/STATUS.md` with actual checks, restart, performance, connection, evaluation and tracing results. Commit each implementation phase through the pre-commit hook.

The full offline suite and the two scripted browser flows are green. The hosted run verified restart and thread reuse, and both evaluations preserved the live queue. Provider rate limits prevented live decisions, payout timing and a completed-claim comparison across concurrency settings. Direct SQL observed ten connections while the Supabase connector's OAuth refresh failed. The hosted Langfuse tag criterion remains open after the trace context fix, which was verified in two scripted sessions. See [the verification results](STATUS.md#verification-results).

The implementation phases are grouped into one local commit with the pre-commit hook.
