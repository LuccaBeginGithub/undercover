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
  await page.goto("/#improvement");
  await signIn(page);
  await page.getByRole("button", { name: "Start round" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Configuration awaiting approval")).toBeVisible({
    timeout: 60000,
  });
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
  await expect(page.getByText("Finished", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Configuration", exact: true }).click();
  await expect(
    page.locator("summary").filter({ hasText: "Version 2" }),
  ).toBeVisible();
});
