# Code standards

1. Keep it simple, do not overcomplicate.
2. Comments only when necessary.
3. Be concise: a short README and no emojis.
4. IMPORTANT: avoid overly defensive code. Handle exceptions only when necessary.
5. Use uv: ALWAYS `uv run`, NEVER `python3`.
6. TypeScript: strict mode, never `any`.

## Production code

- Group code by responsibility and expose a small, typed interface from each module. Give each business rule one owner and reuse it wherever it applies.
- Keep functions short and focused on one job. Use names that describe the action or result, and use early returns where they simplify the main path. Extract helpers that name a meaningful step or remove duplication.

## Agent code

- The service receives work and resumes saved reviews.
- Check a worker's execution or claim receipt in the same transaction as a protected write. Keep receipts out of model tool schemas and propagate them in service headers.
- The graph's nodes coordinate model calls, tool calls, settlement and sign-off.
- Keep the approval interrupt in its own node. Use the saved handler answer to continue the thread, and use the archived decision ID to scope the revised review's model-call allowance.
- Keep direct and gateway routing in `agent/tool_routes.py` and share tool schemas between them. Bind each claim tool to the claim selected by the review. Keep customer memory bound to the assigned customer.
- Keep the gateway's allowlist and payment ceiling in `gateway/` and read-only reference lookups in `context/`. The backend owns payout calculations, decision validation and settlement. Authorize internal bookkeeping separately from model tools.
- Record typed tool activity with source metadata. Enqueue the allowed claim and decision fields from the graph and keep extraction and search in the memory module.
- Instructions tell the model how to work a claim and are served read-only through the API.
- The dispatcher chooses work in code and calls one harness entry point for each claim and run. Each claim keeps its own thread.
- The backend serializes admission and records work before the worker is notified. Renew leases outside the model executor. Limit a failure transition to its execution and child work.

## Dispatch and evaluation

- Keep model accounting and checkpoint recovery in the claim harness. Record the model's usage and cost with the work segment where they occurred.
- Keep evaluation answer keys in the backend scorer. The claim agent receives the copied evidence through the same claim tools it uses during a dispatch.

## Handler and improvement code

- Keep the dashboard's Supabase client and the backend's token verification in their own modules. Derive the handler from the verified session.
- Give the improver its own backend client and checkpoint thread. Keep the claim agent's interface limited to its runtime instructions and claim evidence.
- Define the initial recipe and business settings as data. Keep authorization, budgets, version selection and verdicts in application code.

## Copilot code

- Pass the handler session through the graph runtime context and tool runtime. Persist conversation content, activity and confirmation state in the owning handler's records.
- Bind mutations to the handler's explicit request before reading tool data. Keep action receipts and claim revision checks in the backend transaction. Use aggregate evaluation reads and calculate pilot report values in code.
- Queue only eligible completed messages and replies for bounded handler memory extraction. Scope retrieval and writes by the verified handler ID.
- Render Markdown with workspace links and escaped content. Show confirmation fields and pilot report figures from structured records.
