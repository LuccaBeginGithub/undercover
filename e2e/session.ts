import { expect, type Page } from "@playwright/test";

export async function signIn(page: Page, email = "dana.whitfield") {
  await page.getByLabel("Email address").fill(email + "@undercover.example");
  await page.getByLabel("Password").fill("test-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}
