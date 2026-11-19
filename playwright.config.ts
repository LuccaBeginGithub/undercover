import { defineConfig } from "@playwright/test";

const apiURL = "http://127.0.0.1:8011";
const dashboardURL = "http://127.0.0.1:5181";
export default defineConfig({
  testDir: "e2e",
  outputDir: "e2e/test-results",
  reporter: "list",
  use: { baseURL: dashboardURL },
  webServer: [
    {
      command: "uv run -m e2e.pilot_server --port 8011",
      env: { PILOT_TEST_DELAY: "0.4" },
      url: apiURL + "/api/health",
      reuseExistingServer: false,
    },
    {
      command: "npx vite dashboard --host 127.0.0.1 --port 5181 --strictPort",
      env: { UNDERCOVER_API_URL: apiURL },
      url: dashboardURL,
      reuseExistingServer: false,
    },
  ],
});
