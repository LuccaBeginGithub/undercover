import { expect, test } from "@playwright/test";

test("the dashboard can reach the pilot backend", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "CLM-1025" })).toBeVisible();
  expect((await page.request.get("/api/health")).ok()).toBeTruthy();
});
