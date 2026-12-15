[English](README.md) · [中文](README_CN.md)

# UnderCover

## 1. Project overview

A travel claim can turn on a missing receipt, a policy exclusion or a deductible. UnderCover gives handlers one queue where an agent reads the evidence, cites the applicable policy and claims manual, and records an approval, decline or referral. Handlers can inspect the calculation behind an approval and decide whether to release a held payment.

![Claims queue beside Copilot’s list of payouts awaiting sign-off and referred claims](assets/readme-claims-queue.jpg)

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

| Check | Recorded result and conditions |
| --- | --- |
| Dispatch concurrency | One worker configured for 25 concurrent reviews processed 26 claims in **104.10 s**. A competing evaluation received HTTP 409. This run used SQLite, DeepSeek, direct MCP and disabled memory. |
| Held-out accuracy | One full 25-claim held-out evaluation scored **96% accuracy** (matching outcome and payout within $1) and **80% straight-through** (approve or decline, including approvals held for sign-off). |
| Checkpoint recovery | In PostgreSQL Compose with two replicas, a worker was killed after nine checkpoints. The test advanced the lease past its five-minute expiry. The surviving replica resumed the same claim thread and recorded one decision and one **$420** simulated payment. |
| Duplicate payment protection | In a separate PostgreSQL Compose test with local Auth, a saved Copilot confirmation survived restart. Approval recorded one **$1,420** payment with zero model calls. Repeating the confirmation returned HTTP 409. |
| SQL performance | A read-only replay on the same Supabase records reduced the evaluation budget preflight from **30 SQL calls / 7.296 s** to **3 / 0.597 s**, with the same **$0.060369** estimate. The timing covers that query path only. |
| Automated checks | The last full run documented in Development Status passed **168 Python tests, 18 dashboard tests, 11 Playwright tests** and five service import checks using local Auth and scripted models. A later check of this working tree passed **192 Python tests** (11 optional PostgreSQL cases skipped), then stopped on five ESLint errors. |

Run conditions and detailed measurements are in the [runtime verification](docs/STATUS.md#runtime-verification), [Copilot verification](docs/STATUS.md#copilot-verification) and [SQL replay](docs/STATUS.md#round-two-recovery-and-verification) records.

## 5. Quick start

**Local.** Use Python 3.12, uv and Node.js 26. Create a root `.env` with the following values and create a Supabase Auth account using an email from the [handler roster](data/handlers.json).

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

Compose serves the dashboard at `http://127.0.0.1:8000`. Supabase Auth is required with either database. [Installation guide](setup/INSTRUCTIONS.md) · [Local configuration](docs/STATUS.md#run-locally) · [Compose configuration](docs/STATUS.md#run-with-docker-compose)

## 6. Project origins and scope

UnderCover is the fictional insurer from Edward Donner’s *AI FDE: The Forward Deployed Engineer & Agentic AI Architect*. The original course README is [archived here](README_COURSE.md). This repository does not specify a project-wide license.

The implementation covers claim review, handler supervision and simulated settlement. Validation covers local and Docker Compose runs on course data. Production AWS deployment and accuracy on real insurance claims are unverified.
