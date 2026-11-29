import { expect, test } from "@playwright/test";
import { signIn } from "./session";

test("signs out, saves settings, and persists the theme", async ({ page }) => {
  await page.goto("/#settings");
  await signIn(page);
  await expect(page.getByText("Dana Whitfield", { exact: true })).toBeVisible();
  await page.getByLabel("Approval limit (USD)").fill("1100");
  await page.getByRole("button", { name: "Save settings" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(
    page.getByText("Last changed by HND-01", { exact: false }),
  ).toBeVisible();
  await page.getByLabel("Approval limit (USD)").fill("1000");
  await page.getByRole("button", { name: "Save settings" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await page.getByLabel("Color theme").selectOption("dark");
  await page.reload();
  await expect(page.getByLabel("Color theme")).toHaveValue("dark");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(
    page.getByRole("heading", { name: "UnderCover sign-in" }),
  ).toBeVisible();
  await signIn(page, "marcus.oyelaran");
  await expect(
    page.getByText("A senior claims handler can change platform settings."),
  ).toBeVisible();
  await expect(page.getByLabel("Approval limit (USD)")).toBeDisabled();
});

test("revises and approves a saved proposal", async ({ page }) => {
  test.setTimeout(150000);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/#improvement");
  await signIn(page);
  await expect(
    page.getByRole("heading", { name: "Improvement" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Versions tried" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Start round" })).toBeEnabled();
  await page.getByRole("button", { name: "Start round" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Configuration awaiting approval")).toBeVisible({
    timeout: 60000,
  });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBe(1280);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ colorScheme: "dark" });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBe(390);
  const copilot = page.getByRole("complementary", { name: "Copilot" });
  await expect(copilot).toBeInViewport();
  await copilot.getByRole("button", { name: "Collapse Copilot" }).click();
  await page.getByRole("button", { name: "Reject proposal" }).click();
  await page.getByLabel("Reason for rejection").fill("Use a general rule.");
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Revised general rule.")).toBeVisible();
  await page.getByRole("button", { name: "Approve proposal" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Recipe awaiting approval")).toBeVisible({
    timeout: 60000,
  });
  await page.getByRole("button", { name: "Approve proposal" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Current round" }),
  ).toBeHidden();
  const versions = page.getByRole("region", { name: "Versions tried table" });
  const version = versions
    .getByRole("row")
    .filter({ has: page.getByRole("button", { name: "Version 2" }) });
  await expect(version).toContainText("Rolled back");
  await version.getByRole("button").click();
  await expect(
    versions.getByText(
      "+Apply the policy wording and check all relevant receipts.",
      { exact: true },
    ),
  ).toBeVisible();
  const past = page.getByRole("region", { name: "Past rounds" });
  await expect(past.getByText("Finished", { exact: true })).toBeVisible();
  await past.getByRole("button").click();
  await expect(past.getByRole("table")).toHaveCount(2);
  const recipe = page
    .getByRole("row")
    .filter({ has: page.getByRole("button", { name: "Recipe 2" }) });
  await expect(recipe).toContainText("Current");
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBe(390);
  await page.getByRole("button", { name: "Open Copilot" }).click();
  await expect(copilot).toBeInViewport();
});
