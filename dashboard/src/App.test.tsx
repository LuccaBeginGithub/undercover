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
import type { Claim, QueueRow } from "./claims";

const row: QueueRow = {
  claim_id: "TEST-01",
  customer_name: "Sam",
  claim_type: "trip_delay",
  submitted_on: "2026-05-03",
  amount_claimed: 1010,
  status: "waiting",
  decision_outcome: null,
  payout: null,
};
const original: Claim = {
  ...row,
  incident_date: "2026-05-02",
  incident_location: "Rome",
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
    if (url.endsWith("/queue-review") || url.endsWith("/queue-review/capped")) {
      if (options?.method === "POST")
        queueReview = {
          status: "running",
          total: 1,
          attempted: 0,
          needs_retry: 0,
          summary: null,
          items: [],
        };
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
      expect(options?.body).toBe(JSON.stringify({ handler_id: "H1" }));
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
    else if (url.endsWith("/instructions/queue"))
      body = "Plan the waiting claims.";
    else if (url.endsWith("/instructions")) body = "Apply the policy wording.";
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
  expect(screen.getByRole("columnheader", { name: "Decision" })).toBeDefined();
  expect(screen.getByRole("columnheader", { name: "Payout" })).toBeDefined();
  expect(screen.getByRole("cell", { name: "No decision" })).toBeDefined();
  expect(screen.getByRole("cell", { name: "—" })).toBeDefined();
  expect(screen.queryByText("Claims operations")).toBeNull();
  route("instructions");
  expect(await screen.findByText("Apply the policy wording.")).toBeDefined();
  expect(screen.getByText("Plan the waiting claims.")).toBeDefined();
  expect(screen.queryByRole("textbox")).toBeNull();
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
  fireEvent.change(screen.getByLabelText("Signing handler"), {
    target: { value: "H1" },
  });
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

it("starts the queue once and disables the button while it runs", async () => {
  const fetcher = serve();
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: "Process queue" }));
  const button = await screen.findByRole<HTMLButtonElement>("button", {
    name: "Processing queue…",
  });
  expect(
    fetcher.mock.calls.filter(([, options]) => options?.method === "POST"),
  ).toEqual([["/api/queue-review", { method: "POST" }]]);
  expect(button.disabled).toBe(true);
});

it("validates the trial limit and reports a start error", async () => {
  const fetcher = serve();
  const originalFetch = fetcher.getMockImplementation();
  if (!originalFetch) throw new Error("Missing API mock");
  fetcher.mockImplementation((url, options) => {
    if (url.endsWith("/capped"))
      return Promise.resolve(
        Response.json({ detail: "Already running" }, { status: 409 }),
      );
    return originalFetch(url, options);
  });
  render(<App />);
  const limit = await screen.findByRole("spinbutton", { name: "Trial limit" });
  const trial = screen.getByRole<HTMLButtonElement>("button", {
    name: "Run trial",
  });
  fireEvent.change(limit, { target: { value: "0" } });
  expect(trial.disabled).toBe(true);
  fireEvent.change(limit, { target: { value: "3" } });
  fireEvent.click(trial);
  expect((await screen.findByRole("alert")).textContent).toContain(
    "Already running",
  );
  expect(
    fetcher.mock.calls.find(([url]) => url.endsWith("/capped"))?.[1]?.body,
  ).toBe('{"max_claims":3}');
});
