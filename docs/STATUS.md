# Status

The FastAPI backend seeds SQLite with the 25 pilot claims, linked evidence, policy wording and handlers. The queue, claim detail and agent instructions are available under `/api`. Run `npm run dev` to start the backend and dashboard. Phase 1 passes `npm run check:python`.

Decisions, simulated payments and handler sign-off are stored transactionally. Direct API tests cover the $1,000 boundary, duplicate payment and concurrent sign-off.

The agent reads the instructions, claim and wording through FastAPI. Scripted LangChain runs verify approve, decline, refer and sign-off behavior without calling OpenRouter.

Start a background review with `POST /api/claims/{claim_id}/run` and follow `/activity`. The pilot uses one backend process. An interrupted review returns to waiting or finishes its saved approval under the same payment rules.

The dashboard displays the queue, claim evidence, decisions, simulated payments, live activity and read-only instructions. Browser checks passed on an isolated backend with a scripted model, including sign-off and a referral.
