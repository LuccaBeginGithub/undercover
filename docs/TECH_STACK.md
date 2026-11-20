# Tech stack

- `backend/` uses FastAPI and SQLite for claims, decisions, payments, run progress and the ordered to-do list. Every API operation has an `operation_id`, a one-line docstring and required inputs. A payment is a separate operation that takes the approved amount.
- `agent/` uses LangChain's `create_agent` on OpenRouter. `agent.queue.run(run_id, target)` plans and delegates a queue run. `agent.main.run(claim_id, thread_id)` reviews one claim in a fresh thread. The agents use the backend API for instructions, queue actions, claim evidence, and numbered wording and manual sections. The default is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. Set `MODEL_NAME` in the root `.env` to use a different model, such as `openrouter/free`.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. The agent never sees `data/evals/`, which holds the answer key.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. The OpenRouter key is `OPENROUTER_API_KEY` in `.env`.
