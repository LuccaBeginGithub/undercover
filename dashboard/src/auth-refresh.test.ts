import { beforeEach, expect, it, vi } from "vitest";

const { getSession, refreshSession } = vi.hoisted(() => ({
  getSession: vi.fn(),
  refreshSession: vi.fn(),
}));
vi.mock("@supabase/supabase-js", () => ({
  createClient: () => ({ auth: { getSession, refreshSession } }),
}));

beforeEach(() => {
  vi.resetModules();
  vi.resetAllMocks();
  vi.stubEnv("VITE_SUPABASE_URL", "https://auth.example.test");
  vi.stubEnv("VITE_SUPABASE_PUBLISHABLE_KEY", "test-public-key");
});

it("renews a short handler session before sending a Copilot action", async () => {
  getSession.mockResolvedValue({
    data: {
      session: { access_token: "old", expires_at: Date.now() / 1000 + 100 },
    },
  });
  refreshSession.mockResolvedValue({
    data: { session: { access_token: "renewed" } },
  });
  const { actionAuthorization } = await import("./auth");
  expect(await actionAuthorization()).toBe("Bearer renewed");
  expect(refreshSession).toHaveBeenCalledOnce();
});

it("uses a healthy session without renewing it", async () => {
  getSession.mockResolvedValue({
    data: {
      session: {
        access_token: "current",
        expires_at: Date.now() / 1000 + 3600,
      },
    },
  });
  const { actionAuthorization } = await import("./auth");
  expect(await actionAuthorization()).toBe("Bearer current");
  expect(refreshSession).not.toHaveBeenCalled();
});
