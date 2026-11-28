import { defineConfig } from "@playwright/test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const apiURL = "http://127.0.0.1:8011";
const dashboardURL = "http://127.0.0.1:5181";
const workspace = mkdtempSync(join(tmpdir(), "undercover-e2e-"));
const testDatabase = join(workspace, "claims.sqlite3");
process.once("exit", () => {
  rmSync(workspace, { recursive: true, force: true });
});
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: dashboardURL },
  webServer: [
    {
      command: "uv run -m uvicorn context.server:app --port 8013",
      env: { UNDERCOVER_CONTEXT_KEY: "" },
      url: "http://127.0.0.1:8013/health",
      reuseExistingServer: false,
    },
    {
      command: "uv run -m uvicorn e2e.auth_server:app --port 8012",
      url: "http://127.0.0.1:8012/auth/v1/.well-known/jwks.json",
      reuseExistingServer: false,
    },
    {
      command: "uv run -m e2e.pilot_server --port 8011",
      env: {
        UNDERCOVER_E2E_DB: testDatabase,
        UNDERCOVER_AGENT: "http://127.0.0.1:8003",
        UNDERCOVER_COPILOT: "http://127.0.0.1:8015",
        VITE_SUPABASE_URL: "http://127.0.0.1:8012",
      },
      url: apiURL + "/api/health",
      reuseExistingServer: false,
    },
    {
      command: "uv run -m uvicorn gateway.server:app --port 8014",
      env: {
        UNDERCOVER_API_URL: apiURL,
        UNDERCOVER_API_KEY: "offline-undercover-agent-fixture-key",
        UNDERCOVER_CONTEXT: "http://127.0.0.1:8013/mcp",
        UNDERCOVER_CONTEXT_KEY: "",
        UNDERCOVER_GATEWAY_KEY: "offline-undercover-gateway-fixture-key",
        UNDERCOVER_GATEWAY_CONTEXT_KEY:
          "offline-context-only-gateway-fixture-key",
      },
      url: "http://127.0.0.1:8014/health",
      reuseExistingServer: false,
    },
    {
      command: "uv run -m e2e.pilot_server --agent --port 8003",
      env: {
        UNDERCOVER_E2E_DB: testDatabase,
        PILOT_TEST_DELAY: "0.4",
        UNDERCOVER_API_URL: apiURL,
        UNDERCOVER_CONTEXT: "http://127.0.0.1:8013/mcp",
        UNDERCOVER_CONTEXT_KEY: "",
        UNDERCOVER_GATEWAY_URL: "http://127.0.0.1:8014/mcp",
        UNDERCOVER_GATEWAY_KEY: "offline-undercover-gateway-fixture-key",
      },
      url: "http://127.0.0.1:8003/ping",
      reuseExistingServer: false,
    },
    {
      command: "uv run -m e2e.pilot_server --copilot --port 8015",
      env: {
        UNDERCOVER_E2E_DB: testDatabase,
        UNDERCOVER_API_URL: apiURL,
        UNDERCOVER_GATEWAY_URL: "http://127.0.0.1:8014/mcp",
        UNDERCOVER_GATEWAY_CONTEXT_KEY:
          "offline-context-only-gateway-fixture-key",
      },
      url: "http://127.0.0.1:8015/health",
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --host 127.0.0.1 --port 5181 --strictPort",
      env: {
        UNDERCOVER_API_URL: apiURL,
        UNDERCOVER_TEST: "1",
        VITE_SUPABASE_URL: "http://127.0.0.1:8012",
        VITE_SUPABASE_PUBLISHABLE_KEY: "test-key",
      },
      url: dashboardURL,
      reuseExistingServer: false,
    },
  ],
});
