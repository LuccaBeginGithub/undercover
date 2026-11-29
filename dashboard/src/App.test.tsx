import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "./App";
import { notifyQueueChange, type Claim, type QueueRow } from "./claims";
import { Queue } from "./Queue";

vi.mock("./auth", async (original) => ({
  ...(await original<typeof import("./auth")>()),
  useHandler: () => ({ name: "Dana Whitfield", can_approve_over_limit: true }),
}));
vi.mock("./SignIn", () => ({
  SignIn: ({ children }: { children: React.ReactNode }) => children,
}));

const row: QueueRow = {
  claim_id: "TEST-01",
  summary: "Overnight delay",
  customer_name: "Sam",
  claim_type: "trip_delay",
  submitted_on: "2026-05-03",
  amount_claimed: 1010,
  status: "waiting",
  review_active: false,
  decision_outcome: null,
  payout: null,
};
const original: Claim = {
  ...row,
  incident_date: "2026-05-02",
  incident_location: "Rome",
  evaluation_copy: false,
  summary: "Overnight delay",
  story: "My flight was delayed.",
  items: [{ description: "Hotel", category: "accommodation", amount: 1010 }],
  documents: [{ name: "Hotel receipt", type: "receipt", content: "One night" }],
  policy: {
    policy_id: "P1",
    plan: "premium",
    add_ons: [],
    travelers: ["Sam"],
    purchased_on: "2026-02-01",
    sold_through: "Agency",
    status: "active",
    trip: {
      destination: "Rome",
      departs_on: "2026-05-01",
      returns_on: "2026-05-03",
      trip_cost: 1800,
    },
  },
  customer: {
    customer_id: "C1",
    name: "Sam",
    customer_since: "2020-01-01",
    date_of_birth: "1980-05-02",
    email: "sam@example.com",
    phone: "555",
    address: { city: "Boston" },
    previous_claims: [],
  },
  plan: { deductible: 50, trip_delay_waiting_hours: 6 },
  decision: null,
  payment: null,
};
afterEach(() => {
  cleanup();
  history.replaceState(null, "", "#queue");
  vi.unstubAllGlobals();
  vi.useRealTimers();
});
function route(hash: string) {
  act(() => {
    history.replaceState(null, "", "#" + hash);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}
function serve() {
  let claim = { ...original };
  let queueReview: unknown = null;
  const fetcher = vi.fn((url: string, options?: RequestInit) => {
    let body: unknown;
    if (url.endsWith("/dispatches")) {
      queueReview = {
        id: "run",
        status: "running",
        concurrency: 3,
        started_at: "2026-05-03T11:00:00Z",
        items: [],
        cost: 0,
        seconds: 0,
        claim_seconds: 0,
        outcomes: { approve: 0, decline: 0, refer: 0 },
        missing_usage: 0,
      };
      body = { id: "run" };
    } else if (url.endsWith("/dispatches/latest")) {
      body = queueReview;
    } else if (url.endsWith("/run")) {
      claim = {
        ...claim,
        status: "waiting_for_sign_off",
        decision: {
          outcome: "approve",
          payout: 1010,
          reason: "The receipt confirms the covered cost. The cap applies.",
          section: "Section 3",
        },
      };
    } else if (url.endsWith("/sign-off")) {
      expect(options?.body).toBeUndefined();
      claim = {
        ...claim,
        status: "decided",
        payment: {
          handler_id: "H1",
          amount: 1010,
          paid_at: "2026-05-03",
          signed_off_at: "2026-05-03 11:00:00.123456+00",
        },
      };
      body = claim;
    } else if (url.endsWith("/activity"))
      body = [
        {
          id: 1,
          message: "Read the policy wording.",
          recorded_at: "2026-05-03 11:00:00",
        },
      ];
    else if (url.endsWith("/handlers"))
      body = [{ handler_id: "H1", name: "Alex", can_approve_over_limit: true }];
    else if (url.endsWith("/claims")) body = [row];
    else if (url.endsWith("/copilot/conversations")) body = [];
    else if (url.endsWith("/improvement/overview"))
      body = {
        current: {
          id: 1,
          reason: "Initial version",
          instructions: "Apply the policy wording.",
          model: "DeepSeek",
          reasoning_effort: "low",
        },
        round: null,
        enabled: true,
      };
    else if (url.endsWith("/improvement/history"))
      body = { versions: [], rounds: [] };
    else body = claim;
    return Promise.resolve(Response.json(body === undefined ? {} : body));
  });
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}
it("opens the queue, filters it and displays instructions", async () => {
  serve();
  render(<App />);
  expect(screen.getByRole("status").textContent).toContain("Loading");
  expect(
    (await screen.findByRole("link", { name: "TEST-01" })).getAttribute("href"),
  ).toBe("#claims/TEST-01");
  fireEvent.click(screen.getByRole("button", { name: /^Decided/ }));
  expect(screen.getByText("No claims in this view.")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Show all claims" }));
  expect(screen.getByText("$1,010.00")).toBeDefined();
  expect(
    screen.getByRole("columnheader", { name: "Claim summary" }),
  ).toBeDefined();
  expect(screen.getByText("Overnight delay")).toBeDefined();
  expect(screen.getByRole("columnheader", { name: "Decision" })).toBeDefined();
  expect(screen.getByRole("columnheader", { name: "Payout" })).toBeDefined();
  expect(screen.getByRole("cell", { name: "No decision" })).toBeDefined();
  expect(screen.getByRole("cell", { name: "—" })).toBeDefined();
  expect(screen.queryByText("Claims operations")).toBeNull();
  route("instructions");
  expect(await screen.findByText("Apply the policy wording.")).toBeDefined();
  expect(within(screen.getByRole("main")).queryByRole("textbox")).toBeNull();
  route("configuration");
  expect(
    (await screen.findByRole("link", { name: "Configuration" })).getAttribute(
      "aria-current",
    ),
  ).toBe("page");
  expect(
    await screen.findByRole("heading", { name: "Current configuration" }),
  ).toBeDefined();
});
it("reads evidence, starts review and signs off a saved approval", async () => {
  serve();
  route("claims/TEST-01");
  render(<App />);
  expect(
    await screen.findByRole("heading", { name: "Overnight delay" }),
  ).toBeDefined();
  expect(screen.getByText("My flight was delayed.")).toBeDefined();
  expect(screen.getByText("Hotel receipt")).toBeDefined();
  expect(screen.getByText("No earlier claims.")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Start review" }));
  expect(await screen.findByText("Payment held for sign-off")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Sign off payment" }));
  expect(
    await screen.findByText("Simulated payment recorded · Alex"),
  ).toBeDefined();
  expect(
    screen.getByText("Signed off May 3, 2026, 11:00:00 AM UTC"),
  ).toBeDefined();
  expect(screen.getByText("Read the policy wording.")).toBeDefined();
});
it("recovers from an API failure", async () => {
  const fetcher = serve();
  fetcher.mockResolvedValueOnce(
    Response.json({ detail: "Queue unavailable" }, { status: 503 }),
  );
  render(<App />);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Queue unavailable");
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("TEST-01")).toBeDefined();
});

it("sends the dispatch concurrency and shows a running dispatch", async () => {
  const fetcher = serve();
  render(<App />);
  fireEvent.click(
    await screen.findByRole("button", { name: "Start dispatch" }),
  );
  const dispatch = screen.getByRole("region", { name: "Dispatch" });
  expect(await within(dispatch).findByText("Running")).toBeDefined();
  expect(
    within(dispatch).getByRole<HTMLButtonElement>("button", {
      name: "Dispatch running…",
    }).disabled,
  ).toBe(true);
  expect(
    fetcher.mock.calls.find(([url]) => url.endsWith("/dispatches"))?.[1]?.body,
  ).toBe('{"concurrency":3}');
});

it("stops polling once the dispatch and individual reviews finish", async () => {
  vi.useFakeTimers();
  let dispatch = "running";
  let active = false;
  let reads = 0;
  vi.stubGlobal("fetch", (url: string) => {
    if (url === "/api/claims") {
      reads += 1;
      return Promise.resolve(
        Response.json([
          { ...row, status: "in_progress", review_active: active },
        ]),
      );
    }
    return Promise.resolve(
      Response.json({
        id: "dispatch",
        status: dispatch,
        concurrency: 3,
        started_at: "2026-05-03T11:00:00Z",
        items: [],
        cost: 0,
        seconds: 0,
        outcomes: { approve: 0, decline: 0, refer: 0 },
        missing_usage: 0,
      }),
    );
  });
  render(<Queue />);
  const advance = (ms: number) =>
    act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
    });
  await advance(0);
  expect(reads).toBe(1);
  dispatch = "finished";
  await advance(10_000);
  expect(reads).toBe(2);
  expect(screen.getByRole("status").textContent).toContain("Finished");

  active = true;
  fireEvent.click(screen.getByRole("button", { name: "Refresh queue" }));
  await advance(0);
  expect(reads).toBe(3);
  active = false;
  await advance(10_000);
  expect(reads).toBe(4);
  fireEvent(document, new Event("visibilitychange"));
  await advance(10_000);
  expect(reads).toBe(5);
});

it("briefly follows a send-back that is waiting for the worker", async () => {
  vi.useFakeTimers();
  let reads = 0;
  vi.stubGlobal("fetch", (url: string) => {
    if (url !== "/api/claims") return Promise.resolve(Response.json(null));
    reads += 1;
    return Promise.resolve(Response.json([{ ...row, status: "sent_back" }]));
  });
  render(<Queue />);
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(reads).toBe(1);
  act(() => {
    notifyQueueChange(true);
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(20_000);
  });
  expect(reads).toBeGreaterThan(2);
  const afterPickup = reads;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(10_000);
  });
  expect(reads).toBe(afterPickup);
});

it("validates concurrency and reports a start error", async () => {
  const fetcher = serve();
  const originalFetch = fetcher.getMockImplementation();
  if (!originalFetch) throw new Error("Missing API mock");
  fetcher.mockImplementation((url, options) => {
    if (url.endsWith("/dispatches")) {
      return Promise.resolve(
        Response.json({ detail: "Already running" }, { status: 409 }),
      );
    }
    return originalFetch(url, options);
  });
  render(<App />);
  const input = await screen.findByRole("spinbutton", {
    name: "Claim agents at once",
  });
  const button = screen.getByRole<HTMLButtonElement>("button", {
    name: "Start dispatch",
  });
  fireEvent.change(input, { target: { value: "26" } });
  expect(button.disabled).toBe(true);
  fireEvent.change(input, { target: { value: "5" } });
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Already running",
  );
  expect(
    fetcher.mock.calls.find(([url]) => url.endsWith("/dispatches"))?.[1]?.body,
  ).toBe('{"concurrency":5}');
});

it("starts an evaluation and opens its comparison table", async () => {
  const base = {
    id: "eval-1",
    status: "finished",
    concurrency: 5,
    cost: 0.005,
    seconds: 4,
    claim_seconds: 10,
    missing_usage: 1,
    dataset: "held_out",
    tiny: true,
    model: "scripted",
    reasoning_effort: "low",
    started_at: "2026-05-03",
    scores: {
      decision_accuracy: 0.8,
      accuracy: 0.6,
      cost_of_mistakes: 1500,
      straight_through: 0.8,
      cost_per_claim: 0.001,
      seconds_per_claim: 2,
    },
  };
  const detail = {
    ...base,
    items: [
      {
        claim_id: "EVAL-1",
        source_id: "CLM-1101",
        handler_outcome: "approve",
        handler_payout: 420,
        agent_outcome: "decline",
        outcome: "decline",
        match: false,
        reason: "Costs were excluded.",
        payout: 0,
        cost: 0.001,
        seconds: 2,
      },
    ],
  };
  let started = false;
  const fetcher = vi.fn((url: string, options?: RequestInit) => {
    if (options?.method === "POST") {
      started = true;
      return Promise.resolve(Response.json({ id: base.id }));
    }
    const list = started ? [base] : [];
    return Promise.resolve(
      Response.json(url.endsWith("/eval-1") ? detail : list),
    );
  });
  vi.stubGlobal("fetch", fetcher);
  route("scoreboard");
  render(<App />);
  expect(await screen.findByText("No evaluations yet.")).toBeDefined();
  fireEvent.change(screen.getByLabelText("Dataset"), {
    target: { value: "held_out" },
  });
  fireEvent.change(screen.getByLabelText("Claim count"), {
    target: { value: "5" },
  });
  fireEvent.change(screen.getByLabelText("Claim agents at once"), {
    target: { value: "5" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Start evaluation" }));
  expect(
    await screen.findByRole("link", { name: "Held-out set · Tiny" }),
  ).toBeDefined();
  expect(screen.getByText("$1,500.00 mistake cost")).toBeDefined();
  expect(
    fetcher.mock.calls.find(([, options]) => options?.method === "POST")?.[1]
      ?.body,
  ).toBe('{"dataset":"held_out","tiny":true,"concurrency":5}');
  route("scoreboard/eval-1");
  expect(await screen.findByText("Miss")).toBeDefined();
  expect(screen.getByText("Approved · $420.00")).toBeDefined();
  expect(screen.getByText("Declined · $0.00")).toBeDefined();
  expect(
    screen.getByRole("link", { name: "CLM-1101" }).getAttribute("href"),
  ).toBe("#claims/EVAL-1");
});
