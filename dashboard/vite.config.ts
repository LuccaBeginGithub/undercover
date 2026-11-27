import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

const projectRoot = fileURLToPath(new URL("../", import.meta.url));

function publicBuildSettings(mode: string) {
  const names = ["VITE_SUPABASE_URL", "VITE_SUPABASE_PUBLISHABLE_KEY"];
  const values = loadEnv(mode, projectRoot, names);
  return Object.fromEntries(
    names.map((name) => [
      "import.meta.env." + name,
      JSON.stringify(values[name] ?? ""),
    ]),
  );
}

export default defineConfig(({ command, mode }) => ({
  envPrefix: command === "build" ? [] : "VITE_",
  define: command === "build" ? publicBuildSettings(mode) : {},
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
