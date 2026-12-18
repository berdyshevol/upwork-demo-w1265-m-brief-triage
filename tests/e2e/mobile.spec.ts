import { expect, test } from "@playwright/test";
import { openBrief, runRules } from "./helpers";

test("390px: no horizontal overflow, full review flow usable", async ({ page }) => {
  await openBrief(page, "BR-1001");
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await runRules(page);
  await expect(page.getByTestId("match").first()).toBeVisible();
  await page.getByTestId("decide-pass").click();
  await expect(page.getByTestId("decide-pass")).toHaveAttribute("aria-pressed", "true");
  const overflow2 = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow2).toBeLessThanOrEqual(0);
});

test("390px: other pages fit", async ({ page }) => {
  for (const p of ["/#/import", "/#/api", "/#/library", "/#/scope"]) {
    await page.goto(p);
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, p).toBeLessThanOrEqual(0);
  }
});

test("390px: compact header and the inbox id does not wrap", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("inbox")).toBeVisible();
  const h = (await page.getByTestId("site-header").boundingBox())!.height;
  expect(h).toBeLessThanOrEqual(100);
  await expect(page.getByTestId("sample-badge")).toContainText("Sample data");
  const id = (await page.getByTestId("brief-BR-1001").locator("span.font-mono").boundingBox())!;
  expect(id.height).toBeLessThan(20);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("390px: one-click agent run from the first walkthrough card", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("go-run").click();
  await expect(page.getByTestId("live-trace").or(page.getByTestId("trace"))).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId("evidence")).toBeInViewport();
});
