# Status

The FastAPI backend seeds SQLite with the 25 pilot claims, linked evidence, policy wording and handlers. The queue, claim detail and agent instructions are available under `/api`. Run `npm run dev` to start the backend and dashboard. Phase 1 passes `npm run check:python`.

Decisions, simulated payments and handler sign-off are stored transactionally. Direct API tests cover the $1,000 boundary, duplicate payment and concurrent sign-off.
