# Tech stack

- `backend/` uses FastAPI and SQLAlchemy Core. Set `DATABASE_URL` to a Supabase session pooler URI to store app data in the `undercover` schema. Local runs and tests can use SQLite. Every API operation has an `operation_id`, a one-line docstring and required inputs. Payment is a separate operation that takes the recorded approval amount and enforces sign-off.
- `agent/` runs a synchronous LangGraph claim graph with a checkpoint after each step. It uses Postgres on Supabase and SQLite locally. A LangGraph dispatcher fans out to claim agents and limits concurrent work. Each running claim uses its own Postgres saver on a shared pool of at most four connections. The agent service accepts work through `UNDERCOVER_AGENT` (default `http://127.0.0.1:8002`) and resumes saved attempts. Use Langfuse credentials to trace each claim thread across invocations and tag dispatch and evaluation work with the run ID. The default model is `deepseek/deepseek-v4.1-flash-1017` at low reasoning effort. When `MODEL_NAME` is set in the project’s `.env`, it takes precedence over the fallback and shell settings.
- `backend/` owns configuration and recipe versions, round settings, approval records and verdicts. Its Jev judge uses the OpenRouter Decisions endpoint and records scores and judge costs with the evaluation. Signed handler actions use Supabase Auth tokens checked against the project's public keys.
- `agent/improver.py` uses LangChain with a separate checkpoint thread for each round. It pauses for handler approval and runs evaluations through the claim dispatcher. Both agents honor the project `.env` model setting and fall back to DeepSeek V4.1 Flash 1017.
- `dashboard/`: React, Vite, TypeScript and Supabase Auth.
- `e2e/`: Playwright tests with local Auth, agent and judge stand-ins.
- `data/`: the business data the backend starts from. The backend seeds the labelled evaluation sets and scores copies using answer keys in separate tables. Claim tools read claim evidence and policy records.

Python 3.12 with uv, all in the root `pyproject.toml`. Node 26. The OpenRouter key is `OPENROUTER_API_KEY` in `.env`.
