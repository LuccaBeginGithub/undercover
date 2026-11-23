# Tech stack

- `backend/` uses FastAPI and SQLAlchemy Core. Set `DATABASE_URL` to a Supabase session pooler URI to store app data in the `undercover` schema. Local runs and tests can use SQLite. Every API operation has an `operation_id`, a one-line docstring and required inputs. Payment is a separate operation that takes the recorded approval amount and enforces sign-off.
- `agent/` runs a synchronous LangGraph claim graph with a checkpoint after each step. It uses Postgres on Supabase and SQLite locally. A LangGraph dispatcher fans out to claim agents and limits concurrent work. Each running claim uses its own Postgres saver on a shared pool of at most four connections. The agent service accepts work through `UNDERCOVER_AGENT` (default `http://127.0.0.1:8002`) and resumes saved attempts. Use Langfuse credentials to trace each claim thread across invocations and tag dispatch and evaluation work with the run ID. The default model is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. When `MODEL_NAME` is set in the project’s `.env`, it takes precedence over the fallback and shell settings.
- `dashboard/`: React, Vite and TypeScript.
- `e2e/`: Playwright tests.
- `data/`: the business data the backend starts from. The backend seeds the labelled evaluation sets and scores copies using answer keys in separate tables. Claim tools read claim evidence and policy records.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. The OpenRouter key is `OPENROUTER_API_KEY` in `.env`.
