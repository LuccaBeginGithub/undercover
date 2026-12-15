[English](./README.md) · [中文](./README_CN.md)

# UnderCover

## 1. Project overview

UnderCover automates travel insurance claims review. Agents analyze policies and evidence, calculate payouts and review claims in batches. Durable workflows preserve progress, deterministic rules govern payouts, and senior handlers authorize held payments. Independent evaluations measure whether changes to the agents improve their decisions.

![Claims queue beside Copilot’s list of payouts awaiting sign-off and referred claims](./assets/readme-claims-queue.jpg)

*Copilot flags CLM-1010 for sign-off and CLM-1018 for review. Playwright captured the running dashboard with fictional claims, local Auth and scripted model responses.*

## 2. Core features

- **Concurrent claim review.** A LangGraph dispatcher sends each claim to a separate review graph. One worker replica accepts a dispatch and runs up to 25 reviews concurrently inside that process.
- **Durable execution.** Each attempt saves checkpoints under its own thread ID. If a worker loses its lease, a later dispatch can resume the claim on another replica. The backend checks ownership before accepting writes.
- **Payout calculation and settlement.** Python applies item limits, reimbursements, deductibles and benefit caps. An approval must match the current thread’s calculation to the cent, and a claim lock plus a unique payment key protect settlement on retry.
- **Human approval.** A held queue approval pauses at a LangGraph interrupt. A senior handler can sign off the exact simulated payment in one database transaction or return the decision with a note that stays with the original revision.
- **MCP Gateway and Context Service.** Seven read-only tools expose policy sections, plan limits and governance records with source metadata. The gateway restricts tools by credential and enforces its own $1,000 ceiling on agent payments.
- **Evaluation, judge and self-improvement.** Evaluations score copies of labelled claims. A separate model grades explanations against handler references. A handler-approved candidate configuration becomes active only if held-out scores meet the objectives, improve beyond noise and stay within regression tolerances.
- **Handler Copilot.** Copilot uses the signed-in handler’s permissions to look up claims, launch and follow runs, and send decisions back. Payment confirmation is bound to the displayed decision revision and survives a restart.
- **Langfuse tracing.** With tracing enabled, model and tool calls share a session per claim attempt, with run and improvement-round IDs as tags where applicable. The database separately records work time and provider-reported tokens and cost.

## 3. System architecture

The diagram shows the Docker Compose route. The backend owns business records and reserves work before notifying a worker. The two agent services run separate graphs and write checkpoints to the shared database. Local development defaults to SQLite and calls Context directly.

```mermaid
flowchart LR
    UI["React · TypeScript"] -->|sign in| Auth["Supabase Auth"]
    UI -->|JWT| API["Backend · FastAPI"]
    API -->|POST /invocations| Agent["Agent · LangGraph"]
    API -->|POST /invocations| Chat["Handler Copilot · LangGraph"]
    Agent -->|claim work and report results| API
    Chat -->|handler-authorized tools| API
    Agent -->|MCP| GW["MCP Gateway · Starlette"]
    Chat -->|read-only MCP| GW
    GW -->|HTTP| API
    GW -->|MCP| CTX["Context · FastMCP"]
    API -->|SQLAlchemy Core| DB[("PostgreSQL")]
    Agent -->|checkpoints| DB
    Chat -->|checkpoints| DB
    Agent --> OR["OpenRouter"]
    Chat --> OR
    API -->|Judge| OR
```

## 4. Evaluation and verification

| Check | Result and conditions |
| --- | --- |
| Dispatch concurrency | **26 claims in 104.10 s** on one worker with concurrency set to 25. The run used SQLite, DeepSeek and direct MCP with memory off. |
| Held-out accuracy | **96% accuracy** on 25 claims (same decision, payout within $1). **80% straight-through** counts approvals and declines, including approvals awaiting sign-off. |
| Checkpoint recovery | A worker stopped after nine checkpoints in a two-replica PostgreSQL test. After forced lease expiry, the other replica resumed the same thread and recorded one decision and one **$420** simulated payment. |
| Duplicate payment protection | After a Copilot restart on PostgreSQL, confirming a held payment recorded **$1,420 once**. A second confirmation returned HTTP 409. |
| SQL performance | On the same Supabase records, the budget preflight dropped from **30 queries in 7.296 s** to **3 in 0.597 s** and returned the same estimate. |
| Automated checks | The documented offline run passed **168 Python, 18 dashboard and 11 Playwright tests**, plus 5 service import checks. It used local Auth and scripted models and skipped 11 optional PostgreSQL cases. |

Run conditions and detailed measurements are in the [runtime verification](./docs/STATUS.md#runtime-verification), [Copilot verification](./docs/STATUS.md#copilot-verification) and [SQL replay](./docs/STATUS.md#round-two-recovery-and-verification) records.

## 5. Quick start

**Local.** Use Python 3.12, uv and Node.js 26. Create a root `.env` with the following values and create a Supabase Auth account using an email from the [handler roster](./data/handlers.json).

| Variable | Value |
| --- | --- |
| `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY` | Supabase project URL and public client key. Configure asymmetric JWT signing for the project. |
| `UNDERCOVER_API_KEY` | Random secret shared by backend and claim worker, at least 32 characters. |
| `OPENROUTER_API_KEY` | Provider key for live model and judge calls. Optionally set `MODEL_NAME` to an explicit non-GPT model with tool support. |

Run these commands from the repository root.

```sh
uv sync
npm install
npm run dev
```

Open `http://localhost:5173` and sign in. The backend initializes a fresh SQLite database on first start. API docs are at `http://127.0.0.1:8000/docs`.

**Docker Compose.** In the same `.env`, add distinct random values for `UNDERCOVER_COPILOT_KEY`, `UNDERCOVER_CONTEXT_KEY`, `UNDERCOVER_GATEWAY_KEY` and `UNDERCOVER_GATEWAY_CONTEXT_KEY`. With an existing PostgreSQL database, set `DATABASE_URL` and start the stack.

```sh
docker compose up --build -d --wait
```

For a local PostgreSQL container, set `UNDERCOVER_POSTGRES_PASSWORD` to a URL-safe secret and start the stack with the overlay.

```sh
docker compose -f compose.yaml -f compose.postgres.yaml up --build -d --wait
```

Compose serves the dashboard at `http://127.0.0.1:8000`. Supabase Auth is required with either database. [Installation guide](./setup/INSTRUCTIONS.md) · [Local configuration](./docs/STATUS.md#run-locally) · [Compose configuration](./docs/STATUS.md#run-with-docker-compose)

## 6. Project Origin

This project was developed by following Edward Donner’s course, *AI FDE: The Forward Deployed Engineer & Agentic AI Architect*.

The core functionality, local execution, and Docker Compose deployment have been implemented and verified. Cloud deployment has not yet been implemented.
