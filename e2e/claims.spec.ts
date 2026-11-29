import { handlerHeaders, signIn } from "./session";
import { expect, test, type Page } from "@playwright/test";
import type { Claim } from "../dashboard/src/claims";

async function setApprovalLimit(page: Page, limit: number) {
  const headers = handlerHeaders(page);
  const current = await page.request.get("/api/settings", { headers });
  expect(current.ok()).toBeTruthy();
  const { values } = (await current.json()) as {
    values: Record<string, unknown>;
  };
  const result = await page.request.put("/api/settings", {
    headers,
    data: { ...values, approval_limit_cents: limit },
  });
  expect(result.ok()).toBeTruthy();
}

async function openAndReview(page: Page, id: string) {
  await page.goto("/");
  await signIn(page);
  await page.getByRole("link", { name: id }).click();
  await page.getByRole("button", { name: "Start review" }).click();
}
async function savedClaim(page: Page, id: string): Promise<Claim> {
  const response = await page.request.get("/api/claims/" + id, {
    headers: handlerHeaders(page),
  });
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
  await expect(page.getByText("Claims manual 2026.2 · 10")).toBeVisible();
  await expect(
    page.getByText(/Decided by UnderCover Agent v1.*UTC/),
  ).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Payout calculation" }),
  ).toContainText("Eligible expenses");
  const provenance = page.getByRole("region", { name: "Context used" });
  await expect(
    provenance.getByText("Section 3 · Trip Delay", { exact: true }),
  ).toHaveCount(1);
  await expect(provenance.getByText(/Reviewed /)).toHaveCount(2);
  await expect(page.getByText("Backend refusal")).toBeVisible();
  await expect(page.getByText(/section 14 requires the payout/)).toBeVisible();
  await expect(
    page.getByText(/Called undercover-context___read_section\./).first(),
  ).toBeVisible();
  await expect(
    page.getByText("Context lookup", { exact: true }).first(),
  ).toBeVisible();
  await expect(page.getByText("Memory search", { exact: true })).toBeVisible();
  await expect(page.getByText("Memory save", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Color theme").selectOption("dark");
  await page.goto("/#claims/CLM-1001");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(provenance).toBeVisible();
  await expect(
    page.getByRole("list", { name: "Payout calculation" }),
  ).toBeVisible();
  await page.reload();
  await expect(page.getByText("Requested model PilotModel")).toBeVisible();
  await expect(
    page.getByText(
      "Read policy POL-2001 (UnderCover Premium), documents and history.",
    ),
  ).toBeVisible();
});

test("holds payment until a handler signs off", async ({ page }) => {
  await page.goto("/");
  await signIn(page);
  await setApprovalLimit(page, 110000);
  await page.getByRole("link", { name: "CLM-1002" }).click();
  await page.getByRole("button", { name: "Start review" }).click();
  await expect(page.getByText("Payment held for sign-off")).toBeVisible();
  await expect(
    page.getByText("The gateway refused this payment.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Gateway refusal", { exact: true }),
  ).toBeVisible();
  await setApprovalLimit(page, 100000);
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
  expect(blocked.status()).toBe(401);
  const signoffResponse = page.waitForResponse((response) =>
    response.url().endsWith("/sign-off"),
  );
  await page.getByRole("button", { name: "Sign off payment" }).click();
  expect(await (await signoffResponse).json()).toMatchObject({
    status: "decided",
    payment: { amount: 1000.01, handler_id: "HND-01" },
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
      await expect(
        page.getByText("Payout $0.00", { exact: true }),
      ).toBeVisible();
      const claim = await savedClaim(page, id);
      expect(claim.status).toBe("decided");
      expect(claim.payment).toBeNull();
      expect(claim.decision?.payout).toBe(0);
    },
  );
}

test("gives a senior handler a new review and keeps the prior decision", async ({
  page,
  browser,
}) => {
  await openAndReview(page, "CLM-1024");
  await expect(page.getByText("Payment held for sign-off")).toBeVisible();
  const junior = await browser.newPage();
  try {
    await junior.goto("/#claims/CLM-1024");
    await signIn(junior, "marcus.oyelaran");
    await expect(
      junior.getByText("A senior claims handler must sign off this payment."),
    ).toBeVisible();
    await expect(junior.getByRole("button", { name: "Send back" })).toHaveCount(
      0,
    );
    await expect(
      junior.getByRole("button", { name: "Sign off payment" }),
    ).toHaveCount(0);
  } finally {
    await junior.close();
  }
  await expect(
    page.getByRole("button", { name: "Sign off payment" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Send back", exact: true }).click();
  const submit = page.getByRole("button", { name: "Send back for review" });
  await expect(submit).toBeDisabled();
  await page
    .getByLabel("What should the agent review again?")
    .fill("Verify the original receipt.");
  const accepted = page.waitForResponse((response) =>
    response.url().endsWith("/send-back"),
  );
  await submit.click();
  expect(await (await accepted).json()).toMatchObject({ status: "sent_back" });
  await expect(
    page.getByText("A handler needs to verify the receipt."),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Prior decisions" }),
  ).toBeVisible();
  await expect(
    page.getByText("Verify the original receipt.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(/Sent back by Dana Whitfield · .*UTC/),
  ).toBeVisible();
  await expect(page.getByText("Approve · $1,200.00")).toBeVisible();
});
