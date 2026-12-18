import { expect, test } from "@playwright/test";
import { openBrief, runRules } from "./helpers";

test("timeout + re-run while typing: the question being typed is never overwritten, and is saved without blur", async ({ page }) => {
  await openBrief(page, "BR-1002");
  await runRules(page);
  const qs = page.getByTestId("question-input");
  while ((await qs.count()) < 3) await page.getByTestId("add-question").click();
  await qs.nth(2).fill("Which dealer groups");
  await qs.nth(2).blur();
  await expect(page.getByTestId("saved")).toContainText("Saved");
  const before = await qs.evaluateAll((els) => els.map((e) => (e as HTMLTextAreaElement).value));

  await page.getByTestId("simulate-timeout").check();
  await page.getByTestId("run-agent").click(); // "Re-run agent"
  await expect(page.getByTestId("run-running")).toBeVisible();
  await expect(page.getByTestId("run-running")).not.toContainText("((");

  const failedAt = page.getByTestId("run-failed").waitFor({ timeout: 20_000 }).then(() => Date.now());
  await qs.nth(2).focus();
  await page.keyboard.press("ControlOrMeta+End");
  const typed = " exist today, how are their prices set, and who maintains the price lists in the ERP?";
  await page.keyboard.type(typed, { delay: 110 }); // ~9 s of continuous typing, no blur
  const typingEnded = Date.now();

  expect(await failedAt).toBeLessThan(typingEnded); // the run failed and the view refreshed while the reviewer was typing
  await expect(page.getByTestId("run-failed")).toContainText("Nothing was lost");
  await expect(qs.nth(2)).toHaveValue("Which dealer groups" + typed);
  expect(await qs.nth(2).evaluate((el) => el === document.activeElement)).toBe(true);
  const after = await qs.evaluateAll((els) => els.map((e) => (e as HTMLTextAreaElement).value));
  expect(after.slice(0, 2)).toEqual(before.slice(0, 2));

  // debounce-saved while still focused: no blur needed
  await expect(page.getByTestId("saved")).toContainText("Saved");
  await page.waitForTimeout(1200);

  await page.getByTestId("retry").click();
  await expect(page.getByTestId("retry-ok")).toBeVisible({ timeout: 20_000 });
  await expect(qs.nth(2)).toHaveValue("Which dealer groups" + typed);

  await page.reload();
  await expect(page.getByTestId("question-input").nth(2)).toHaveValue("Which dealer groups" + typed);
});

test("first walkthrough card opens BR-1001 and starts the agent in one click", async ({ page }) => {
  await page.goto("/");
  const started = Date.now();
  await page.getByTestId("go-run").click();
  await expect(page).toHaveURL(/brief=BR-1001/);
  await expect(page.getByTestId("live-trace").or(page.getByTestId("trace"))).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId("live-trace").or(page.getByTestId("trace"))).toContainText(/extract_requirements|search_projects/);
  expect(Date.now() - started).toBeLessThan(10_000);
  await expect(page.getByTestId("run-history")).toBeAttached();
});

test("match chips are unique per project", async ({ page }) => {
  await openBrief(page, "BR-1001");
  await runRules(page);
  const matches = page.getByTestId("match");
  await expect(matches.first()).toBeVisible();
  for (const m of await matches.all()) {
    const chips = await m.locator("span.rounded-full").allInnerTexts();
    expect(new Set(chips).size).toBe(chips.length);
  }
});

test("a dealer portal that only mentions invoices gets 'No relevant past project', said once", async ({ page }) => {
  await page.goto("/#/import");
  await page.getByTestId("csv-file").setInputFiles({
    name: "briefs.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("external_id,title,description\nDP-1,Dealer portal,\"Dealer portal: dealers log in, see their invoices and order history.\"\n"),
  });
  await page.getByTestId("upload-csv").click();
  await expect(page.getByTestId("import-report")).toContainText("1 created");
  await openBrief(page, "DP-1");
  await runRules(page);
  const none = page.getByTestId("no-match");
  await expect(none).toContainText("No relevant past project");
  expect(((await none.innerText()).match(/No relevant past project/gi) ?? []).length).toBe(1);
  await expect(page.getByTestId("match")).toHaveCount(0);
});

test("own key: OpenAI or Anthropic detected, key + model id sent as headers only", async ({ page }) => {
  await openBrief(page, "BR-1003");
  await page.getByText("Optional: use your own OpenAI or Anthropic key").click();
  await page.getByLabel("Your OpenAI or Anthropic API key").fill("sk-proj-e2e-not-a-real-key");
  await expect(page.getByTestId("byok-provider")).toContainText("Detected: OpenAI key");
  await page.getByLabel("Model id (optional)").fill("gpt-5-mini");

  let sent: Record<string, string> = {};
  await page.route("**/api/briefs/BR-1003/runs", async (route) => {
    sent = route.request().headers();
    const headers = { ...sent };
    delete headers["x-model-key"];
    delete headers["x-model-id"];
    await route.continue({ headers }); // never send the fake key to a provider
  });
  await page.getByTestId("engine").selectOption("rules");
  await page.getByTestId("run-agent").click();
  await expect(page.getByTestId("trace")).toBeVisible();
  expect(sent["x-model-key"]).toBe("sk-proj-e2e-not-a-real-key");
  expect(sent["x-model-id"]).toBe("gpt-5-mini");
  expect(sent["x-anthropic-key"]).toBeUndefined();

  await page.getByLabel("Your OpenAI or Anthropic API key").fill("sk-ant-e2e");
  await expect(page.getByTestId("byok-provider")).toContainText("Detected: Anthropic key");
  await page.getByLabel("Your OpenAI or Anthropic API key").fill("");
});

test("favicon is served and the page loads without 404s", async ({ page, request }) => {
  const missing: string[] = [];
  page.on("response", (r) => { if (r.status() === 404) missing.push(r.url()); });
  await page.goto("/");
  await expect(page.getByTestId("inbox")).toBeVisible();
  await page.waitForLoadState("networkidle");
  expect((await request.get("/favicon.svg")).status()).toBe(200);
  expect(await page.locator("link[rel=icon]").getAttribute("href")).toBe("/favicon.svg");
  expect(missing).toEqual([]);
});

test("1440px: inbox ids stay on one line", async ({ page }) => {
  await page.goto("/");
  const id = page.getByTestId("brief-BR-1001").locator("span.font-mono");
  const box = await id.boundingBox();
  expect(box!.height).toBeLessThan(20);
});
