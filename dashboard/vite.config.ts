import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig(({ command, mode }) => ({
  envDir:
    command === "serve" &&
    mode === "development" &&
    process.env.UNDERCOVER_TEST !== "1"
      ? ".."
      : false,
  plugins: [react()],
  server: {
    proxy: {
      "/api": process.env.UNDERCOVER_API_URL ?? "http://127.0.0.1:8000",
    },
  },
  test: {
    environment: "jsdom",
    coverage: {
      include: ["src/**"],
      exclude: ["src/main.tsx"],
      thresholds: { statements: 80 },
    },
  },
}));
