import { handlerHeaders, signIn } from "./session";
import { expect, test } from "@playwright/test";
import type { Run } from "../dashboard/src/runs";

test("shows the saved dispatch with the requested concurrency and claim outcomes", async ({
  page,
}) => {
  await page.goto("/");
  await signIn(page);
  await page.getByLabel("Claim agents").fill("3");
  const accepted = page.waitForResponse((response) =>
    response.url().endsWith("/api/dispatches"),
  );
  await page.getByRole("button", { name: "Start dispatch" }).click();
  expect((await accepted).status()).toBe(202);
  const panel = page.getByRole("region", { name: "Dispatch" });
  await expect(panel.getByText("3 agents")).toBeVisible();
  await expect(panel.getByRole("status")).toContainText("Finished", {
    timeout: 30000,
  });
  await expect(
    panel.getByRole("link", { name: "CLM-1025", exact: true }),
  ).toBeVisible();
  const response = await page.request.get("/api/dispatches/latest", {
    headers: handlerHeaders(page),
  });
  const run = (await response.json()) as Run;
  expect(run.concurrency).toBe(3);
  expect(run.items.find((item) => item.claim_id === "CLM-1025")?.status).toBe(
    "waiting_for_sign_off",
  );
});

test("starts a held-out evaluation and opens its claim comparisons", async ({
  page,
}) => {
  await page.goto("/#scoreboard");
  await signIn(page);
  const headers = handlerHeaders(page);
  const before = (await (
    await page.request.get("/api/claims", { headers })
  ).json()) as unknown;
  await page.getByLabel("Dataset").selectOption("held_out");
  await page.getByLabel("Five tiny claims").check();
  await page.getByLabel("Claim agents").fill("5");
  const accepted = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/evaluations") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Start evaluation" }).click();
  expect((await accepted).status()).toBe(202);
  const row = page.getByRole("row").filter({ hasText: "Held-out set · Tiny" });
  await expect(row).toContainText("Finished");
  await row.getByRole("link").click();
  await expect(
    page.getByText("Finished · 5 agents", { exact: false }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "Handler decision" }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "Agent decision" }),
  ).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(5);
  await page.locator("tbody a").first().click();
  await expect(page.getByRole("link", { name: "← Scoreboard" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Sign off payment" }),
  ).toHaveCount(0);
  const after = (await (
    await page.request.get("/api/claims", { headers })
  ).json()) as unknown;
  expect(after).toEqual(before);
});
