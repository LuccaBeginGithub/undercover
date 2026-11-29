import { expect, test, type Page } from "@playwright/test";
import { signIn } from "./session";

async function ask(page: Page, message: string) {
  const input = page.getByRole("textbox", { name: "Ask the Copilot" });
  await input.fill(message);
  await input.press("Enter");
}

test("shows live cards, formats answers, and keeps a confirmation after reload", async ({
  page,
}) => {
  await page.goto("/#claims/CLM-1018", { waitUntil: "domcontentloaded" });
  await signIn(page);
  const sidebar = page.getByRole("complementary", { name: "Copilot" });
  await expect(sidebar.getByText("Hello, Dana.")).toBeVisible();
  await page.getByRole("button", { name: "Start review", exact: true }).click();
  const reason = "The evidence is incomplete. Request the missing receipt.";
  await expect(page.getByText(reason, { exact: true })).toBeVisible();
  await page.goto("/#claims/CLM-1010");
  await page.getByRole("button", { name: "Start review", exact: true }).click();
  await expect(page.getByText("Payment held for sign-off")).toBeVisible();
  await page.goto("/#claims/CLM-1011");
  await page.getByRole("button", { name: "Start review", exact: true }).click();
  await expect(page.getByText("Payment held for sign-off")).toBeVisible();

  await sidebar.getByRole("button", { name: "What needs me today?" }).click();
  await expect(sidebar.getByText("Payouts awaiting sign-off")).toBeVisible();
  await expect(sidebar.getByRole("link", { name: "CLM-1010" })).toBeVisible();
  await expect(sidebar.getByText("list_claims", { exact: true })).toBeVisible();
  await ask(page, "这些claim分别为什么refer");
  const referral = sidebar.getByRole("listitem").filter({ hasText: reason });
  await expect(referral.getByRole("link", { name: "CLM-1018" })).toBeVisible();
  await expect(sidebar.getByText(/^2 model calls/)).toHaveCount(2);
  await sidebar.getByRole("button", { name: "New chat" }).click();

  await ask(page, "Read CLM-1001");
  await expect(sidebar.getByText(/^Working ·/)).toBeVisible();
  await expect(sidebar.getByRole("table")).toBeVisible();
  await expect(sidebar.getByRole("link", { name: "CLM-1001" })).toHaveAttribute(
    "href",
    "#claims/CLM-1001",
  );
  await ask(page, "Send CLM-1011 back with a note: Check the receipts again.");
  await expect(
    sidebar.getByText(/Sent back CLM-1011 for review/),
  ).toBeVisible();
  await ask(page, "Sign off on CLM-1011");
  await expect(
    sidebar
      .getByText("This claim is not waiting for sign-off.", { exact: true })
      .last(),
  ).toBeVisible();
  await page.goto("/#queue");
  const claims = page.getByRole("region", { name: "Claim list" });
  await expect(claims.getByRole("row", { name: /CLM-1011/ })).toContainText(
    "Decided",
  );
  const payout = claims.getByRole("row", { name: /CLM-1010/ });
  await expect(payout).toContainText("Waiting for sign-off");
  await ask(page, "Sign off CLM-1010");
  await expect(
    sidebar.getByRole("region", { name: "Confirm payment" }),
  ).toBeVisible();
  await expect(
    sidebar.getByRole("textbox", { name: "Ask the Copilot" }),
  ).toBeDisabled();
  await page.reload();
  const card = sidebar.getByRole("region", { name: "Confirm payment" });
  await expect(card).toContainText("$1,160.00");
  await card.getByRole("button", { name: "Sign off and pay" }).click();
  await expect(sidebar.getByText(/Signed off CLM-1010/)).toBeVisible();
  await expect(payout).toContainText("Decided");

  await sidebar.getByRole("button", { name: "New chat" }).click();
  await expect(sidebar.getByText("Hello, Dana.")).toBeVisible();
  const history = sidebar.getByRole("button", { name: "Previous chats" });
  await history.press("Enter");
  const chat = sidebar.getByRole("button", { name: /Read CLM-1001/ });
  await expect(chat).toBeVisible();
  await chat.press("Escape");
  await expect(chat).toBeHidden();
  await history.click();
  await chat.click();
  await expect(sidebar.getByText(/Signed off CLM-1010/)).toBeVisible();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(sidebar).toBeInViewport();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBe(390);
  await sidebar.getByRole("button", { name: "Collapse Copilot" }).click();
  await page.reload();
  await expect(
    page.getByRole("button", { name: "Open Copilot" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Open Copilot" }).click();
  await expect(sidebar.getByText(/Signed off CLM-1010/)).toBeVisible();
});
