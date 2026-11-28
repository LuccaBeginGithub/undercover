FROM node:22.22.2-bookworm-slim AS dashboard
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY dashboard ./dashboard
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_PUBLISHABLE_KEY
RUN VITE_SUPABASE_URL="${VITE_SUPABASE_URL}" \
    VITE_SUPABASE_PUBLISHABLE_KEY="${VITE_SUPABASE_PUBLISHABLE_KEY}" npm run build

FROM python:3.12-slim-bookworm AS python-base
COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_NO_CACHE=1

FROM python-base AS backend
RUN uv sync --locked --only-group server --no-install-project
COPY backend ./backend
COPY undercover_core ./undercover_core
COPY data ./data
COPY context/plans.yaml context/policy_wording.md context/claims_manual.md ./context/
COPY --from=dashboard /app/dashboard/dist ./dashboard/dist
USER 65532:65532
CMD ["uv", "run", "--no-sync", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python-base AS agent
RUN uv sync --locked --only-group runtime --no-install-project
COPY agent ./agent
COPY undercover_core ./undercover_core
USER 65532:65532
CMD ["uv", "run", "--no-sync", "-m", "uvicorn", "agent.service:app", "--host", "0.0.0.0", "--port", "8002"]

FROM python-base AS copilot
RUN uv sync --locked --only-group copilot --no-install-project
COPY agent ./agent
COPY undercover_core ./undercover_core
USER 65532:65532
CMD ["uv", "run", "--no-sync", "-m", "uvicorn", "agent.copilot_service:app", "--host", "0.0.0.0", "--port", "8081"]

FROM python-base AS context
RUN uv sync --locked --only-group context --no-install-project
COPY context ./context
COPY undercover_core ./undercover_core
USER 65532:65532
CMD ["uv", "run", "--no-sync", "-m", "uvicorn", "context.server:app", "--host", "0.0.0.0", "--port", "8006"]

FROM python-base AS gateway
RUN uv sync --locked --only-group gateway --no-install-project
COPY gateway ./gateway
COPY undercover_core ./undercover_core
USER 65532:65532
CMD ["uv", "run", "--no-sync", "-m", "uvicorn", "gateway.server:app", "--host", "0.0.0.0", "--port", "8007"]
