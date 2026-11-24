import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { Improvement } from "./Improvement";
import { SettingsPage } from "./Settings";

const session = vi.hoisted(() => ({ senior: true }));
vi.mock("./auth", () => ({
  auth: null,
  useHandler: () => ({ can_approve_over_limit: session.senior }),
}));

beforeEach(() => {
  vi.stubGlobal("localStorage", { getItem: () => null, setItem: vi.fn() });
  Object.defineProperty(HTMLDialogElement.prototype, "showModal", {
    configurable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true;
    },
  });
});
afterEach(() => {
  cleanup();
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  session.senior = true;
});

const measures = {
  accuracy: 0.1,
  grade: 0.15,
  cost_per_claim: 0.15,
  seconds_per_claim: 0.15,
};
const settings = {
  values: {
    approval_limit_cents: 100000,
    budget: 0.5,
    concurrency: 25,
    objectives: { accuracy: 0.6, grade: 1 },
    noise: measures,
    tolerance: measures,
  },
  models: {
    deepseek: {
      reasoning_efforts: ["low"],
      input_price: 0.3,
      output_price: 1.2,
    },
  },
  last_change: { handler_id: "HND-01", changed_at: "2026-05-03" },
};

it("confirms an audited settings change and switches theme", async () => {
  const fetcher = vi.fn((_url: string, options?: RequestInit) =>
    Promise.resolve(Response.json(options?.method === "PUT" ? {} : settings)),
  );
  vi.stubGlobal("fetch", fetcher);
  render(<SettingsPage />);
  const input = await screen.findByLabelText("Approval limit (USD)");
  fireEvent.change(input, { target: { value: "1200" } });
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  expect(screen.getByRole("dialog")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => {
    expect(
      fetcher.mock.calls.find(([, init]) => init?.method === "PUT")?.[1]?.body,
    ).toContain('"approval_limit_cents":120000');
  });
  fireEvent.change(screen.getByLabelText("Color theme"), {
    target: { value: "dark" },
  });
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(screen.getByText("deepseek")).toBeDefined();
});

it("keeps settings read-only for a claims handler", async () => {
  session.senior = false;
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(Response.json(settings))),
  );
  render(<SettingsPage />);
  expect(
    await screen.findByText(
      "A senior claims handler can change platform settings.",
    ),
  ).toBeDefined();
  expect(screen.queryByRole("button", { name: "Save settings" })).toBeNull();
});

const proposal = {
  kind: "change",
  diff: "-Old\n+New",
  args: {
    reason: "Check receipts.",
    model: "DeepSeek",
    reasoning_effort: "low",
  },
  previous_model: "DeepSeek",
  previous_effort: "low",
};
const round = {
  id: "round-1",
  status: "waiting_change",
  progress: 0,
  started_at: "2026-05-04",
  settings: settings.values,
  recipe_version: 1,
  candidate: null,
  before: {},
  after: {},
  cost: 0.1,
  proposal,
  reviews: [],
};
const finished = {
  ...round,
  id: "round-2",
  status: "finished",
  candidate: 2,
  proposal: null,
  verdict: "kept",
  verdict_reason: "Accuracy improved.",
  before: measures,
  after: measures,
  reviews: [
    {
      ...proposal,
      approved: true,
      handler_id: "HND-01",
      review_reason: "",
      at: "2026-05-03",
    },
  ],
};

it("shows the proposed diff and records rejection and approval", async () => {
  const fetcher = vi.fn((_url: string, options?: RequestInit) =>
    Promise.resolve(
      Response.json(
        options?.method === "POST"
          ? {}
          : {
              enabled: true,
              rounds: [round, finished],
              recipes: [
                {
                  id: 1,
                  recipe: "Read results.",
                  diff: "",
                  reason: "Initial version",
                },
              ],
            },
      ),
    ),
  );
  vi.stubGlobal("fetch", fetcher);
  render(<Improvement />);
  expect(await screen.findByText("Proposal", { exact: true })).toBeDefined();
  expect(screen.getByRole("img")).toBeDefined();
  expect(
    screen.getByText("Accuracy improved.", { exact: false }),
  ).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Reject proposal" }));
  const reason = screen.getByLabelText("Reason for rejection");
  fireEvent.change(reason, { target: { value: "Use a general rule." } });
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => {
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  fireEvent.click(screen.getByRole("button", { name: "Approve proposal" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  await waitFor(() => {
    expect(
      fetcher.mock.calls
        .filter(([, init]) => init?.method === "POST")
        .map(([url, init]) => [url, init?.body]),
    ).toEqual([
      [
        "/api/improvement/round-1/review",
        '{"approved":false,"reason":"Use a general rule."}',
      ],
      ["/api/improvement/round-1/review", '{"approved":true,"reason":""}'],
    ]);
  });
});

it("shows empty history and reports a failed start", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init?: RequestInit) =>
      Promise.resolve(
        init?.method === "POST"
          ? Response.json(
              { detail: "A dispatch is already running." },
              { status: 409 },
            )
          : Response.json({ enabled: true, rounds: [], recipes: [] }),
      ),
    ),
  );
  render(<Improvement />);
  expect(
    await screen.findByText(
      "Completed candidate evaluations will appear here.",
    ),
  ).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Start round" }));
  fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
  expect(await screen.findByRole("alert")).toBeDefined();
  expect(screen.getByText("A dispatch is already running.")).toBeDefined();
});
