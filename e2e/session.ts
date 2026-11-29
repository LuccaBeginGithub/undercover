import { expect, type Page } from "@playwright/test";

const handlerTokens = new WeakMap<Page, string>();

export async function signIn(page: Page, email = "dana.whitfield") {
  await page.getByLabel("Email address").fill(email + "@undercover.example");
  await page.getByLabel("Password").fill("test-password");
  const session = page.waitForRequest((request) =>
    request.url().endsWith("/api/session"),
  );
  await page.getByRole("button", { name: "Sign in" }).click();
  const authorization = (await (await session).allHeaders()).authorization;
  expect(authorization).toMatch(/^Bearer /);
  handlerTokens.set(page, authorization);
  await expect(
    page.getByRole("button", { name: "Account menu" }),
  ).toBeVisible();
}

export function handlerHeaders(page: Page) {
  const authorization = handlerTokens.get(page);
  if (!authorization)
    throw new Error("Sign in before calling the handler API.");
  return { Authorization: authorization };
}
