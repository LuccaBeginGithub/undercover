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
- The graph's nodes coordinate model calls, tool calls, settlement and sign-off.
- Tools expose claim evidence and calculations through the backend. The backend owns decisions, payments and sign-off rules.
- Instructions tell the model how to work a claim and are served read-only through the API.
- The dispatcher chooses work in code and calls one harness entry point for each claim and run. Each claim keeps its own thread.

## Dispatch and evaluation

- Keep model accounting and checkpoint recovery in the claim harness. Record the model's usage and cost with the work segment where they occurred.
- Keep evaluation answer keys in the backend scorer. The claim agent receives the copied evidence through the same claim tools it uses during a dispatch.

## Handler and improvement code

- Keep the dashboard's Supabase client and the backend's token verification in their own modules. Derive the handler from the verified session.
- Give the improver its own backend client and checkpoint thread. Keep the claim agent's interface limited to its runtime instructions and claim evidence.
- Define the initial recipe and business settings as data. Keep authorization, budgets, version selection and verdicts in application code.
