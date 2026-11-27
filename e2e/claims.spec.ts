import { handlerHeaders, signIn } from "./session";
import { expect, test, type Page } from "@playwright/test";
import type { Claim } from "../dashboard/src/claims";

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
      const claim = await savedClaim(page, id);
      expect(claim.status).toBe("decided");
      expect(claim.payment).toBeNull();
      expect(claim.decision?.payout).toBe(0);
    },
  );
}
