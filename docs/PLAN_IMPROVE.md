# The claim agent improver and handler sign-in

This plan follows [the Improve brief](IMPROVE.md) and the existing claim swarm. It builds sign-in first, then configuration and settings, the judge, the improver, and the dashboard finish and live checks.

**Course sidenote.** Read [Week 2 Day 5](../labs/week2day5.ipynb) for implementation style for the judge, configuration versions and improver. The lab's GPT-6 Luna examples are reference material only. They do not set the model for this build. For both the claim agent and improver, a nonblank `MODEL_NAME` in the project `.env` takes priority over version settings; if it is missing or blank, use `deepseek/deepseek-v4.1-flash-1017`. Follow the brief wherever it differs from the lab.

## Phase 1. Add handler sign-in and authorize actions

Add Supabase Auth sign-in to the dashboard and verify access tokens in the backend. Store handler emails, identify the signed-in handler on every protected action, and enforce the different permissions for Dana and the other handlers. Keep the agent's service-to-backend calls open as specified for this build.

- [x] With `.env` moved out of the way, `npm run check:python` passes. Backend tests use a local signing key and auth stand-in, and verify valid, invalid, expired and unknown-handler tokens.
- [x] API tests verify sign-in is required for sign-off, dispatch, evaluation, round start and stop, proposal approval and rejection, and settings changes. Requests without a valid handler receive 401 or 403 and record no changes.
- [x] Permission tests verify Marcus Oyelaran and Priya Raman cannot sign off over the limit, start or stop a round, approve or reject a proposal, or change a setting. Dana Whitfield can do those actions. Agent service writes to `/api/runs` remain available without handler sign-in.
- [x] Dashboard tests cover signed-out routing, successful sign-in, displaying the signed-in handler, sign-out and action authorization states.
- [x] Playwright with the Auth stand-in signs in as Dana, verifies her identity in the header, signs out, and confirms protected pages return to sign-in. The stand-in uses isolated keys and no Supabase credentials.

## Phase 2. Version the claim configuration and add settings

Move instructions, model and reasoning effort into backend-owned configuration versions, and add the Configuration and Settings pages. Store allowed model metadata and operational objectives in data files and the database. Keep `.env` `MODEL_NAME` as the runtime model source when nonblank, ahead of any version's model; otherwise fall back to DeepSeek V4.1 Flash. A run still records the effective model and the other configuration fields from its version.

- [x] Backend tests verify seeding creates version 1 with the current instructions and `deepseek/deepseek-v4.1-flash-1017`, resets versions and recipes on `npm run seed`, and records configuration version on every dispatch and evaluation.
- [x] Model configuration tests verify a nonblank project `.env` `MODEL_NAME` wins over a conflicting shell value and version model, a blank or missing setting falls back to DeepSeek, and the selected model is recorded on the run. Tests do not read service credentials from `.env`.
- [x] Tests verify a version diff is computed with `difflib`, proposal metadata is retained, allowed model choices and reasoning levels are validated, and the agent's version endpoint returns no evaluation scores or handler decisions.
- [x] Settings API tests verify the brief's seeded defaults, persistence and audit identity/time for each change, bounds and validation, and the new approval limit applies only to decisions recorded after the change.
- [x] Dashboard tests and Playwright verify the Configuration page lists versions and readable diffs, Settings shows current values and model prices, Dana can make an authorized setting change, and a non-authorized handler sees why a change is unavailable.
- [x] `npm run check:python` and `npm run check:ts` pass with test databases and no live model calls.

## Phase 3. Add the backend judge and evaluation grades

Add a dedicated backend module for Jev through OpenRouter's Decisions endpoint. Keep handler reference answers inside the backend. Grade each decided evaluation claim, calculate evaluation and version measures, and include judge cost in the evaluation. Use the lab's three questions and endpoint behavior while following the brief's timeouts and error handling.

- [x] Seeding tests verify evaluation labels include handler reason and policy reference. Scoring tests verify the claim agent cannot read handler answers, including through copy tools or its configuration endpoint.
- [x] Stubbed judge tests verify state includes handler and agent decisions, reasons and references; the returned score is retained, the highest-probability grade determines the letter, and both checks remain probabilities and display as yes/no.
- [x] Tests verify an undecided claim receives F without a judge request, a judge failure is marked ungraded and excluded from averages, and judge cost is recorded. Calls run in parallel, time out after 10 seconds and have SDK retries disabled.
- [x] Hand-worked fixtures verify decision accuracy, grade, mistake cost, straight-through rate, cost and time measures, version comparison rules, and rollback when a required score is unavailable.
- [x] Judge endpoint configuration is read once from the environment and tests point it at a local stand-in. `npm run check:python` passes without network or provider credentials.

## Phase 4. Build the improver service and Improvement page

Add the improver as a separate LangChain agent and client module. It reads only the permitted evaluation results, uses the versioned recipe, proposes configuration and recipe changes for handler approval, and runs evaluations through the existing dispatcher. Persist round state and approvals in the backend and a separate LangGraph checkpointer so a waiting round survives a restart. Enforce the one-run rule and each round's spending limit.

- [x] Tests verify the improver's `read_results` includes evaluation-set handler reasons and held-out scores only, never held-out answers, and the claim-agent client still cannot read scores or handler decisions.
- [x] Tests with a stub model verify improver calls use `.env` `MODEL_NAME` when set and otherwise DeepSeek V4.1 Flash; parallel tool calls are disabled and per-round call limits are enforced.
- [x] Tests verify proposals change no active configuration before approval, rejection reasons return to the improver, disallowed models return for revision, and handler identity is recorded before resuming an approval or rejection.
- [x] Tests verify improver and judge costs count toward the round limit, an unaffordable evaluation is refused, a cut-short evaluation is stopped, and a stopped round cannot add work or change the current version. A round holds its starting settings if global settings change mid-round.
- [x] Restart tests verify a round waiting for approval resumes on its saved thread, round IDs do not collide after reseed, a stop before verdict preserves the current version, and a stop after verdict preserves the verdict's result.
- [x] Service tests verify dispatches and evaluations are refused while improver work is active, improver evaluations can run within their own round, and dispatches can run while a round waits for handler approval.
- [x] Dashboard tests cover live round progress, rounds newest first, proposal diffs and approval controls, rejection reason entry, scores before and after, verdict, cost, version chart and recipe history. Playwright signs in and approves a test proposal that completes through the API.
- [x] `npm run check:python` and `npm run check:ts` pass with stub model, judge and Auth services.

## Phase 5. Finish the dashboard, update docs and run the live checks

Bring the existing dashboard pages to the Improve brief's enterprise standard in light and dark themes. Update the product spec, stack, process, code standards, status and data guide. Then run the brief's live scenarios once, using the project `.env` model selection rule and keeping the work within the prescribed Supabase reseed and run sequence.

- [x] UI review verifies page headings, navigation, spacing, aligned tables, right-aligned amounts and units, clear status words and colors, readable diffs, stable refreshes, and actionable loading, empty and error states on a laptop viewport in both themes. Confirm dialogs protect actions that change settings or agent behavior.
- [x] Playwright signs in, runs two improvement rounds as Dana, rejects the first proposal with a reason, approves the next and subsequent proposals, and verifies live progress, round history, before/after scores, verdict and cost. Configuration shows version history and diffs.
- [x] After one `npm run seed`, verify the two rounds and an N=25 dispatch. Verify Marcus cannot sign off a held payout or change settings, then verify Dana can sign off the same payout and the simulated payment is recorded once. The dispatch check ran between the original stop and the recovery of round two.
- [x] Langfuse API verification finds each round's improver activity in one session and its evaluation claim traces tagged by round and run. Report the observed difference between version 1's two held-out runs beside the configured noise and tolerance.
- [ ] Verify live judge grades for configuration v3. OpenRouter's Decisions endpoint returned HTTP 403 during all three resumed evaluations. The saved workflow reached the brief's missing-grade rollback verdict.
- [x] Record actual DeepSeek model, run results and spend. Do not apply the lab's GPT-6 Luna cost estimate. Never create or delete AWS resources.
- [x] Update `docs/SPEC.md`, `docs/TECH_STACK.md`, `docs/PROCESS.md`, `docs/CODE_STANDARDS.md`, `docs/STATUS.md` and `data/README.md` to match the delivered behavior. Ensure `npm run check` passes with `.env` unavailable and the full suite uses only isolated stand-ins.

### Live verification results

One Supabase reseed was used. The first round completed, rolled back configuration v2 on the time tolerance and approved recipe v2. The second round originally stopped before evaluation with a local backend HTTP read timeout. Dana resumed its saved checkpoint with the existing v1 baseline and approved v3 candidate. All three remaining evaluation runs finished and the round rolled back v3 under the missing-grade rule. Dana approved recipe v3. The current configuration is v1.

The dispatch recovered its remaining 21 claims after the database connection pool stalled. All 25 claims had saved decisions across the two dispatch runs. Marcus was denied and Dana signed off the same claim before one simulated payment was recorded. Scores, trace verification, spend, and the unresolved judge access error are recorded in [the run results](STATUS.md#round-two-recovery-and-verification).
