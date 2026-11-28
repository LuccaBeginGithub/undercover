# Process

`uv sync` and `npm install` at the repo root install everything, including a git pre-commit hook. `npm run dev` starts the backend, agent service, context service, Copilot and dashboard. `npm run seed` reseeds the selected database. See [STATUS.md](STATUS.md) for the run commands.

`npm run check` runs every check:

- Python: ruff (lint and format), pyright, and pytest with 80% coverage
- TypeScript: ESLint, Prettier, tsc, and vitest with 80% coverage
- Service packaging: isolated imports of the backend, agent, Copilot, context and gateway using their deployment dependency groups
- Playwright end-to-end tests with scripted claim and Copilot workers, local Auth and judge, MCP context and gateway, and isolated SQLite

The pre-commit hook runs the format, lint, type and unit test checks on every commit.

## Planning

When asked to plan, as in "Please plan the pilot", write the plan to `docs/PLAN.md` and write no code.

- Split the work into phases, usually 5 or 6, each building on the last.
- Give each phase detailed success criteria that you can verify yourself: tests that pass, commands and their output, API calls and their responses, and pages you check in the browser with the Playwright MCP server. Write each one as a checkbox.
- Then stop and wait until you are asked to implement the plan.

## Implementing

When asked to implement the plan, as in "Please implement the plan for the pilot", build every phase in order without stopping. For each phase:

1. Build it, with tests.
2. Check every success criterion and fix whatever fails.
3. Tick off its criteria in `docs/PLAN.md` and update `docs/STATUS.md`.
4. Commit. The pre-commit hook runs the checks; if it fails, fix the problem and commit again.

When the last phase is done, run `npm run check` and report the results.

## Live swarm checks

Reseed Supabase once for the prescribed live suite. Start at three agents, stop during a dispatch, restart, and dispatch at 25. Then run the full evaluation set at 25 and the five tiny held-out claims at five. Record resume, payout timing, connection counts, scores and trace tags in `docs/STATUS.md`.

## Live improvement checks

Verify handler sign-in and the OpenRouter key before the planned Supabase reseed. Run two rounds as Dana, including a rejected proposal, then one N=25 dispatch. Confirm a held payment requires Dana's sign-off, record actual spending, and report both held-out baseline results and Langfuse trace tags. The claim agent and improver use the project `.env` model setting.

When testing a replacement judge, check it against examples with known rubric outcomes first. Use `uv run -m backend.regrade` with the IDs of the finished baseline and candidate evaluations to grade their saved explanations. A repeat picks up missing grades for the configured judge. The Scoreboard uses a recheck after all its claims have grades. Original grades and round verdicts are retained, and supplemental judge costs are tracked with the evaluation.

## Rules

- Add tests with each change. Use SQLite and stub models. Load `.env` for development commands and keep test processes isolated from service credentials.
- Outside a plan, commit each change once you have checked it.
- Run `npm run check` before you hand work over.
- Never use `git commit --no-verify`.
- Never lower a threshold, turn off a rule or exclude a file to get a green run. If a rule looks wrong, stop and ask.
- Keep `docs/STATUS.md` up to date.
- Never push.
- Don't open `data/evals/` unless you're asked to.
- Everything must work on Windows: write `package.json` scripts as `uv run` commands or `.mjs` files.

## Live security checks

Use a dedicated verification database for one `npm run seed`. With the default model, run the agent CLI on CLM-1001, dispatch the rest of the queue and evaluate the evaluation set’s tiny five. Verify the sign-in boundary, CLM-1901’s screening referral, the other claims’ screening results and the simulated payment on Dana’s sign-off. Use Playwright on the built dashboard and record the models and costs in `docs/STATUS.md`. Smoke-test the PostgreSQL Compose overlay with a disposable volume and check that records survive a restart.

## Live context checks

Seed a dedicated verification database once. Use the direct context route with memory disabled, run CLM-1005 followed by CLM-1006, dispatch the remaining claims at 25, and run the evaluation set's five tiny claims. Use Playwright and a handler session to check the decisions and source provenance in the built dashboard. Record model and judge spend in `docs/STATUS.md`. In a disposable PostgreSQL Compose project, verify the gateway ceiling, customer-scoped retrieval of the extracted CLM-1005 note for CLM-1006, and reset of the product's memory records.

## Live Runtime checks

Seed a dedicated verification database once and use the direct context route with memory disabled. Sign in as Dana through Playwright. Start a 25-agent dispatch, confirm a competing start gets 409, send one held decision back with a note and check the prior and revised decisions. Sign off a second held claim and run the evaluation set's five tiny claims. Record outcomes and costs in `docs/STATUS.md`.

Run `uv run pytest --no-cov -q backend/tests/test_runtime.py` with `UNDERCOVER_RUNTIME_TEST_DATABASE_URL` set to a disposable PostgreSQL server and a role that can create test databases. Without that setting the PostgreSQL cases are skipped and the SQLite cases run. In a disposable Compose project, scale the agent to two replicas, stop the worker running a saved review and verify that the next dispatch after expiry resumes its checkpoint and records one decision and payment.

## Live Copilot checks

Seed a dedicated database once. Use direct context with memory off. As Dana, dispatch with 10 agents, ask about a held decision, send that decision back with a note, confirm a different held payment, and request the pilot report in the same conversation. Compare the report with the Scoreboard and claim records. Restart the services, verify the conversation, and check that Marcus is refused sign-off. Use the disposable PostgreSQL Compose stack to verify gateway provenance, handler memory isolation and reset. Record the models, available costs and results in [STATUS.md](STATUS.md#copilot-verification).
