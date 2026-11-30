import { signIn } from "./session";
import { expect, test } from "@playwright/test";

test("the dashboard can reach the pilot backend", async ({ page }) => {
  await page.goto("/");
  await signIn(page);
  await expect(page.getByRole("link", { name: "CLM-1025" })).toBeVisible();
  expect((await page.request.get("/api/health")).ok()).toBeTruthy();
});

test("the dashboard keeps the selected language across sign-in and reload", async ({
  page,
}) => {
  await page.goto("/", { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Language · 中文" }).click();
  await expect(
    page.getByRole("heading", { name: "登录 UnderCover" }),
  ).toBeVisible();
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.locator("html")).toHaveAttribute("lang", "zh-CN");
  await page.getByLabel("电子邮箱").fill("dana.whitfield@undercover.example");
  await page.getByLabel("密码").fill("test-password");
  await page.getByRole("button", { name: "登录", exact: true }).click();

  await expect(page.getByRole("heading", { name: "理赔队列" })).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "理赔摘要" }),
  ).toBeVisible();
  await page
    .getByRole("region", { name: "理赔列表" })
    .getByRole("link", { name: "CLM-1001" })
    .click();
  await expect(page.getByRole("heading", { name: "理赔详情" })).toBeVisible();
  const story = page.locator(".story");
  await expect(story).toHaveText(/\S/);
  const original = await story.textContent();
  const switchBack = page.getByRole("button", { name: "语言 · English" });
  await switchBack.click();
  await expect(
    page.getByRole("heading", { name: "Claim details" }),
  ).toBeVisible();
  await expect(story).toHaveText(original ?? "");
  await expect(page.locator("html")).toHaveAttribute("lang", "en");

  await page.getByRole("button", { name: "Language · 中文" }).click();
  await page.getByRole("link", { name: "评估看板", exact: true }).click();
  await expect(page.getByLabel("数据集")).toBeVisible();
  await page.getByRole("link", { name: "改进", exact: true }).click();
  await expect(page.getByRole("heading", { name: "试用版本" })).toBeVisible();
  await page.getByRole("link", { name: "配置", exact: true }).click();
  await expect(page.getByRole("heading", { name: "当前配置" })).toBeVisible();
  await page.getByRole("button", { name: "账户菜单" }).click();
  await page.getByRole("link", { name: "设置", exact: true }).click();
  await expect(page.getByRole("heading", { name: "外观" })).toBeVisible();

  await page.setViewportSize({ width: 320, height: 780 });
  const copilot = page.getByRole("complementary", { name: "理赔助手" });
  await expect(copilot.getByRole("button", { name: "历史对话" })).toBeVisible();
  await expect(
    copilot.getByRole("button", { name: "我们达到了约定的试点成功标准吗？" }),
  ).toBeVisible();
  await copilot
    .getByRole("textbox", { name: "向理赔助手提问" })
    .fill("请查看理赔");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    320,
  );
  await switchBack.click();
  await expect(page.getByRole("heading", { name: "Appearance" })).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "Ask the Copilot" }),
  ).toHaveValue("请查看理赔");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    320,
  );
});
