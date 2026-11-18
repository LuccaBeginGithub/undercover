# Claims pilot

A handler opens a waiting claim, starts the UnderCover Agent, and watches it read the evidence and apply the policy wording. The handler can then see what the agent decided, why, and how much is payable. An approval over $1,000 stays approved while its payment waits for a handler.

For the pilot, a handler starts one claim at a time from the dashboard. FastAPI owns claim state and simulated payments in SQLite. The agent and dashboard use the same API, so both see the same decision after a refresh or a backend restart.

## Phase 1. Put the queue and its evidence behind the API

Extend the existing FastAPI app. Seed SQLite on first use from the named claims, policies, customers, plans, handlers and company files. Map the seed status `open` to **Waiting**. Join the records by ID so a decision uses the right travel dates, add-ons, plan limits and customer history. Serve the full policy wording and the pilot instructions from fixed, read-only endpoints.

- [x] On a fresh test database, `GET /api/health` returns 200 with `{"status":"ok"}`. `GET /api/claims` returns 200 with exactly the 25 IDs from `data/claims.json`, each waiting. Restarting the app preserves those rows and any subsequent work.
- [x] `GET /api/claims/CLM-1001` returns Maya Patel's $420.00 claim, its story, itemized expenses and document text, policy `POL-2001`, Premium terms and customer history. Requesting an unknown claim returns 404.
- [x] `GET /api/policy-wording` returns the full version 2026.1 contract, including section 10. `GET /api/instructions` returns the instructions the agent will use. A seed test succeeds with only the named pilot files present. The claims manual, evaluation sets and security fixtures stay outside the loader and API.
- [x] `npm run check:python` passes with the new seed and API tests. Tests use temporary databases.

## Phase 2. Enforce decisions, sign-off and payment in SQLite

Record the outcome, proposed payout, two- or three-sentence explanation and policy section. Track the queue status separately from the outcome. Make payment a separate API operation with a required amount. The backend checks that amount against the saved approval and the company's sign-off limit before writing a simulated payment. Store amounts in cents and apply each write in a transaction.

| Recorded outcome | What the handler sees | When the claim is decided |
| --- | --- | --- |
| Approve, payout up to $1,000 | In progress while the payment is recorded | Once the simulated payment is recorded |
| Approve, payout over $1,000 | Waiting for sign-off, with approved amount and reason | Once a handler signs off and the simulated payment is recorded |
| Decline or refer | Decided, with the outcome and its reason | As soon as the decision is recorded |

- [x] With an in-progress test claim, posting a decision to `POST /api/claims/{id}/decision` persists the outcome, reason, section and payout. Declines and referrals carry zero payout. An invalid outcome or a missing required field returns 422.
- [x] For a $1,000.00 approval, `POST /api/claims/{id}/payment` with that amount succeeds without sign-off. For $1,000.01, the same call returns 409, writes zero payments, and leaves the claim waiting for sign-off. Trying a smaller amount also fails.
- [x] `POST /api/claims/{id}/sign-off` records the selected handler and releases the exact approved payment through the same payment checks. The response shows **Decided** and the paid amount. Duplicate or simultaneous requests produce only one payment.
- [x] Direct API tests also block payment before a decision, after a decline or referral, and for an amount different from the approval. An agent cannot replace a saved approval to get around the limit. `npm run check:python` passes.

## Phase 3. Have the agent decide one claim

Keep the existing LangChain `create_agent` and `run(claim_id, thread_id)` entry point. Fetch the instructions over HTTP. Give the agent tools to read the assigned claim and wording, record its decision and request payment. Sign-off belongs to the handler. Instruct the agent to check coverage and evidence, apply per-item limits, recoveries, deductibles and benefit caps in policy order, and cite the section supporting its conclusion. When required evidence is missing, it should explain what a handler needs to resolve.

- [ ] Scripted model tests exercise the entry point through the backend API and verify the claim ID, thread ID, instructions and tool results. The agent has no filesystem, database, generic HTTP or sign-off tool.
- [ ] On an invented Premium baggage claim with a single eligible $400 item, a $40 carrier recovery and a $50 deductible, the example in the test applies the $300 item limit first. The stub submits $210.00, a two- or three-sentence reason and the relevant policy sections. The backend records the decision and payment.
- [ ] Stub scenarios exercise a decline, a referral for missing evidence, and an approval above the limit. The last run finishes with the proposed amount visible and payment pending. Check the instructions against these examples separately from testing the scripted tool calls.
- [ ] `npm run check:python` passes using the stub model. Configuration tests verify OpenRouter, `openai/gpt-6-luna` with low reasoning effort by default, and the `MODEL_NAME` override. Automated tests require no provider key.

## Phase 4. Start a run and show its progress

Add a start operation that moves a waiting claim to **In progress**, allocates a thread ID and runs the agent in the background. Save short, ordered activity entries for observable actions such as reading documents, checking wording and recording a decision. Let the dashboard poll for these entries while a run is active.

- [ ] `POST /api/claims/{id}/run` returns 202 with a thread ID before a paused stub finishes. A concurrent start for the same claim returns 409 and starts no second agent.
- [ ] While the stub is paused after a tool call, `GET /api/claims/{id}/activity` already shows the completed step. After release, the entries are in execution order, belong to that claim and agree with its stored outcome and payment status.
- [ ] A stub failure appears in the activity. A failed run with no decision can be started again. A failure after saving a decision preserves it and allows any outstanding payment step to finish under the original sign-off rules, exactly once.
- [ ] `npm run check:python` passes. An OpenAPI contract test verifies a unique explicit operation ID, a one-line docstring and required inputs for every API operation.

## Phase 5. Give handlers the queue, claim detail and instructions

Replace the React health screen with a queue and a full claim view. Put the evidence, live activity, decision, cited reason and payment status together so a handler can review an approval before signing. Display the instructions read-only. Follow the brand's type, colors, rounded panels and USD formatting, with a text label for each status.

- [ ] Using Playwright MCP at `http://localhost:5173`, open the queue on fresh data and see 25 waiting claims. Open CLM-1001 and match its story, items, documents, policy, history and $420.00 requested amount to the API response.
- [ ] With a controlled stub run, click **Start review** and see **In progress** and a new activity entry before completion. The finished claim shows the outcome, explanation and policy section. Returning to the queue or refreshing preserves the result.
- [ ] In Playwright MCP, open a claim waiting for sign-off. Verify the approved amount, select a handler and sign off. The detail and queue show **Decided**, with one simulated payment. A referred claim instead shows the evidence or judgment needed.
- [ ] Open the instructions screen and compare its read-only text with `GET /api/instructions`. Check keyboard access, readable status labels and USD formatting in light and dark mode. `npm run check:ts` passes strict typing, formatting, lint and component tests, including loading and API failure states.

## Phase 6. Verify the pilot from the handler's desk

Drive the React app, FastAPI backend and SQLite database together with Playwright. Substitute a scripted model at the model boundary so the tests cover real decisions and payment writes reproducibly. Keep the test database isolated from the handler's queue. Comparing model accuracy against handler decisions remains a later evaluation.

- [ ] `npm run e2e` passes for straight-through approval, approval awaiting sign-off, decline and referral. The sign-off case checks the unpaid record before the click and the single paid record after a reload.
- [ ] From the repo root, `uv sync` and `npm install` succeed. `npm run dev` serves the API and dashboard. Use Playwright MCP to revisit the queue, a claim with its activity, and the instructions page through the Vite proxy.
- [ ] `npm run check` exits 0 with Ruff, Pyright, pytest, Prettier, ESLint, TypeScript, Vitest and Playwright passing. Python and TypeScript meet their existing 80% coverage thresholds. New scripts run on Windows and macOS.
- [ ] At the end of each implementation phase, tick the verified criteria, update `docs/STATUS.md` and commit with the pre-commit hook enabled. The final status includes the commands to run the pilot and its checks, how to configure the OpenRouter key and model override, and how to complete a sign-off.
