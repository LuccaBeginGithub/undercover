import { expect, test, type Page } from "@playwright/test";
import type { Claim, QueueRow } from "../dashboard/src/claims";

async function openAndReview(page: Page, id: string) {
  await page.goto("/");
  await page.getByRole("link", { name: id }).click();
  await page.getByRole("button", { name: "Start review" }).click();
}
async function savedClaim(page: Page, id: string): Promise<Claim> {
  const response = await page.request.get("/api/claims/" + id);
  expect(response.ok()).toBeTruthy();
  return (await response.json()) as Claim;
}

test("pays an approval through the agent and shows progress", async ({
  page,
}) => {
  await openAndReview(page, "CLM-1001");
  await expect(
    page.getByText("Read policy wording 2026.1, section 3: Trip Delay.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByText("Simulated payment recorded", { exact: true }),
  ).toBeVisible();
  const claim = await savedClaim(page, "CLM-1001");
  expect(claim.payment?.amount).toBe(420);
  expect(claim.status).toBe("decided");
  await expect(page.getByText("Section 3", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByText("Requested model PilotModel")).toBeVisible();
  await expect(
    page.getByText(
      "Read policy POL-2001 (UnderCover Premium), documents and history.",
    ),
  ).toBeVisible();
});

test("holds payment until a handler signs off", async ({ page }) => {
  await openAndReview(page, "CLM-1002");
  await expect(page.getByText("Payment held for sign-off")).toBeVisible();
  const held = await savedClaim(page, "CLM-1002");
  expect(held.payment).toBeNull();
  expect(held.decision?.payout.toFixed(2)).toBe("1000.01");
  await page.getByRole("link", { name: "← Claims queue" }).click();
  const row = page.getByRole("row").filter({ hasText: "CLM-1002" });
  const decisionBadge = row.locator(".badge", { hasText: "Approved" });
  await expect(decisionBadge).toBeVisible();
  await expect(row.getByRole("cell", { name: "$1,000.01" })).toBeVisible();
  await expect(
    row.getByRole("cell", { name: "Waiting for sign-off" }),
  ).toBeVisible();
  await row.getByRole("link", { name: "CLM-1002" }).click();
  const blocked = await page.request.post("/api/claims/CLM-1002/payment", {
    data: { amount: 1000.01 },
  });
  expect(blocked.status()).toBe(409);
  await page.getByLabel("Signing handler").selectOption("HND-01");
  const signoffResponse = page.waitForResponse((response) =>
    response.url().endsWith("/sign-off"),
  );
  await page.getByRole("button", { name: "Sign off payment" }).click();
  expect(await (await signoffResponse).json()).toMatchObject({
    status: "in_progress",
    payment: null,
    signoff: { handler_id: "HND-01" },
  });
  await expect(
    page.getByText("Simulated payment recorded · Dana Whitfield"),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByText("Decided", { exact: true })).toBeVisible();
  await expect(
    page.getByText(/^Signed off [A-Z][a-z]{2} \d.* UTC$/),
  ).toBeVisible();
  const paid = await savedClaim(page, "CLM-1002");
  expect(paid.payment).toMatchObject({ amount: 1000.01, handler_id: "HND-01" });
  await expect(
    page.getByText("Simulated payment recorded.", { exact: true }),
  ).toHaveCount(1);
  await page.getByRole("link", { name: "← Claims queue" }).click();
  await expect(
    page.getByRole("row").filter({ hasText: "CLM-1002" }),
  ).toContainText("Decided");
});

for (const [id, outcome, reason] of [
  [
    "CLM-1003",
    "Decline",
    "The loss falls within an exclusion. No payout is due.",
  ],
  [
    "CLM-1004",
    "Refer",
    "The evidence is incomplete. Request the missing receipt.",
  ],
]) {
  test(
    outcome + " records a cited decision without payment",
    async ({ page }) => {
      await openAndReview(page, id);
      await expect(page.getByText(outcome, { exact: true })).toBeVisible();
      await expect(page.getByText(reason, { exact: true })).toBeVisible();
      const claim = await savedClaim(page, id);
      expect(claim.status).toBe("decided");
      expect(claim.payment).toBeNull();
      expect(claim.decision?.payout).toBe(0);
    },
  );
}

test("runs a capped trial and keeps the to-do list after reload", async ({
  page,
}) => {
  await page.goto("/");
  const response = await page.request.get("/api/claims");
  const claims = (await response.json()) as QueueRow[];
  const waiting = claims.filter((claim) => claim.status === "waiting").length;
  await page.getByRole("spinbutton", { name: "Trial limit" }).fill("5");
  const started = page.waitForResponse((request) =>
    request.url().endsWith("/api/queue-review/capped"),
  );
  await page.getByRole("button", { name: "Run trial" }).click();
  expect((await started).request().postDataJSON()).toEqual({ max_claims: 5 });
  await page.reload();
  const todo = page.getByRole("region", { name: "Run to-do list" });
  await expect(todo.getByText("5 of 5 worked")).toBeVisible();
  await expect(todo.getByText("Done", { exact: true })).toHaveCount(5);
  await expect(page.getByRole("button", { name: /^Waiting \d/ })).toContainText(
    String(waiting - 5),
  );
  const claim = todo.getByRole("link").first();
  await claim.click();
  await expect(
    page.getByText(/Read claims manual 2026\.2, section 10/),
  ).toBeVisible();
  await page.getByRole("link", { name: "Agent instructions" }).click();
  await expect(
    page.getByRole("heading", { name: "Running the queue" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Working a claim" }),
  ).toBeVisible();
});

test("processes the full waiting queue with one action", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "CLM-1025" })).toBeVisible();
  const response = await page.request.get("/api/claims");
  const claims = (await response.json()) as QueueRow[];
  const waiting = claims.filter((claim) => claim.status === "waiting");
  expect(waiting.length).toBeGreaterThan(1);

  await page.getByRole("button", { name: /^Decided/ }).click();
  await page.getByRole("button", { name: "Process queue" }).click();
  await expect(
    page.getByRole("button", { name: "Processing queue…" }),
  ).toBeDisabled();
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Processing queue…" }),
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Process queue", exact: true }),
  ).toBeDisabled({ timeout: 25_000 });
  await expect(page.getByText(/Queue review finished/)).toBeVisible();
  const reviewed = await Promise.all(
    waiting.map((claim) => savedClaim(page, claim.claim_id)),
  );
  expect(reviewed.every((claim) => claim.decision !== null)).toBe(true);
  const held = reviewed.find((claim) => claim.claim_id === "CLM-1025");
  expect(held).toMatchObject({ status: "waiting_for_sign_off", payment: null });

  await page
    .getByRole("region", { name: "Run to-do list" })
    .getByRole("link", { name: "CLM-1025" })
    .click();
  await page.getByLabel("Signing handler").selectOption("HND-01");
  await page.getByRole("button", { name: "Sign off payment" }).click();
  await expect(
    page.getByText("Simulated payment recorded · Dana Whitfield"),
  ).toBeVisible();
  expect((await savedClaim(page, "CLM-1025")).payment?.amount).toBe(1200);
});
