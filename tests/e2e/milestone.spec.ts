import { expect, request, test } from "@playwright/test";
import { openBrief, runRules } from "./helpers";

test("first visit: sample data label, six briefs, milestone walkthrough", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("sample-badge")).toContainText("Sample data");
  await expect(page.getByTestId("inbox").locator("a[data-testid^='brief-']")).toHaveCount(6);
  await expect(page.getByTestId("walkthrough")).toContainText("Same brief arrives twice");
  await expect(page.getByRole("link", { name: "Built by Oleg Berdyshev" })).toHaveAttribute("href", "https://oleg-berdyshev.vercel.app");
});

test("same brief twice: re-import updates by external ID, never duplicates", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("inbox").locator("a[data-testid^='brief-']")).toHaveCount(6);
  await page.getByTestId("import-v1").click();
  await expect(page.getByTestId("import-report")).toContainText("6 unchanged");
  await expect(page.getByTestId("import-report")).toContainText("0 created");

  await page.getByTestId("import-v2").click();
  const report = page.getByTestId("import-report");
  await expect(report).toContainText("1 created");
  await expect(report).toContainText("1 updated");
  await expect(report).toContainText("5 unchanged");
  await expect(page.getByTestId("updated-note")).toContainText("BR-1001 updated to revision 2");
  await expect(page.getByTestId("updated-note")).toContainText("not duplicated");
  await expect(page.getByTestId("inbox").locator("a[data-testid^='brief-']")).toHaveCount(7);
  await expect(page.getByTestId("brief-BR-1001")).toContainText("rev 2");

  await openBrief(page, "BR-1001");
  await expect(page.getByTestId("brief-description")).toContainText("VAT ID");
  await page.getByText("Import history").click();
  await expect(page.getByTestId("import-history")).toContainText("updated");
});

test("CSV upload from a file uses the same upsert", async ({ page }) => {
  await page.goto("/#/import");
  await page.getByTestId("csv-file").setInputFiles({
    name: "briefs.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("external_id,title,description\nBR-1002,Dealer ordering portal,Now with SAP Business One.\nNEW-1,Website relaunch,A multilingual website on a CMS.\n"),
  });
  await page.getByTestId("upload-csv").click();
  await expect(page.getByTestId("import-report")).toContainText("1 created");
  await expect(page.getByTestId("import-report")).toContainText("1 updated");
});

test("REST API: documented curl, import key upserts the same brief", async ({ page, baseURL }) => {
  await page.goto("/#/api");
  const curl = await page.getByTestId("curl").innerText();
  expect(curl).toContain("POST");
  const key = curl.match(/X-Import-Key: ([^"]+)"/)![1];

  const outsider = await request.newContext({ baseURL }); // like curl: no cookie, only the key
  const body = { external_id: "BR-1003", title: "Beehive scale firmware", description: "Firmware plus a small web dashboard." };
  const first = await (await outsider.post("/api/briefs", { data: body, headers: { "X-Import-Key": key } })).json();
  expect(first.updated).toBe(1);
  const second = await (await outsider.post("/api/briefs", { data: body, headers: { "X-Import-Key": key } })).json();
  expect(second.unchanged).toBe(1);
  expect((await outsider.post("/api/briefs", { data: body })).status()).toBe(401);
  await outsider.dispose();

  await page.goto("/");
  await expect(page.getByTestId("inbox").locator("a[data-testid^='brief-']")).toHaveCount(6);
  await expect(page.getByTestId("brief-BR-1003")).toContainText("rev 2");

  await page.goto("/#/api");
  await page.getByTestId("api-send").click();
  await expect(page.getByTestId("import-report")).toContainText("1 updated");
});

test("agent run: requirements, up to 3 projects with explanations + source links, open questions, tool trace", async ({ page }) => {
  await openBrief(page, "BR-1001");
  await runRules(page);
  await expect(page.getByTestId("requirements")).toContainText("Billing");
  const matches = page.getByTestId("match");
  await expect(matches.first()).toContainText("P-001");
  expect(await matches.count()).toBeLessThanOrEqual(3);
  await expect(matches.first()).toContainText("dunning");
  await expect(page.getByTestId("trace")).toContainText("search_projects");
  await expect(page.getByTestId("trace")).toContainText("get_project");
  await expect(page.getByTestId("questions").getByTestId("question-input").first()).toHaveValue(/payment provider/);

  await matches.first().getByTestId("source-link").filter({ hasText: "Retro notes" }).click();
  await expect(page).toHaveURL(/#\/library\/P-001\?section=retro/);
  await expect(page.getByTestId("project-P-001")).toContainText("Retro notes");
});

test("no past project fits: says so instead of forcing a match", async ({ page }) => {
  await openBrief(page, "BR-1003");
  await runRules(page);
  await expect(page.getByTestId("no-match")).toContainText("No relevant past project");
  await expect(page.getByTestId("match")).toHaveCount(0);
});

test("AI timeout: run fails, reviewer retries, edited questions and decision survive", async ({ page }) => {
  await openBrief(page, "BR-1001");
  await runRules(page);
  const qs = page.getByTestId("question-input");
  await qs.first().fill("Stripe or Mollie? They mentioned SEPA direct debit on the call.");
  await qs.first().blur();
  await page.getByTestId("add-question").click();
  await qs.last().fill("Who owns the member data today?");
  await qs.last().blur();
  await page.getByTestId("decide-follow_up").click();
  await expect(page.getByTestId("saved")).toContainText("Saved");

  await page.getByTestId("simulate-timeout").check();
  await page.getByTestId("run-agent").click();
  await expect(page.getByTestId("run-running")).toBeVisible();
  await expect(page.getByTestId("run-failed")).toContainText("timed out", { timeout: 20_000 });
  await expect(qs.first()).toHaveValue("Stripe or Mollie? They mentioned SEPA direct debit on the call.");

  await page.getByTestId("retry").click();
  await expect(page.getByTestId("retry-ok")).toBeVisible({ timeout: 20_000 });
  await expect(qs.first()).toHaveValue("Stripe or Mollie? They mentioned SEPA direct debit on the call.");
  await expect.poll(() => qs.evaluateAll((els) => els.map((e) => (e as HTMLTextAreaElement).value))).toContain("Who owns the member data today?");
  await expect(page.getByTestId("decide-follow_up")).toHaveAttribute("aria-pressed", "true");

  await page.reload(); // stored in the database, not in the tab
  await expect(page.getByTestId("question-input").first()).toHaveValue("Stripe or Mollie? They mentioned SEPA direct debit on the call.");
  await expect(page.getByTestId("brief-BR-1001")).toContainText("Follow up");
  await page.getByText("Run history").click();
  await expect(page.getByTestId("run-history")).toContainText("failed");
});

test("project library shows 12 fictional projects", async ({ page }) => {
  await page.goto("/#/library");
  await expect(page.locator("[data-testid^='project-P-']")).toHaveCount(12);
  await page.goto("/#/scope");
  await expect(page.getByText("How this demo maps to your scope")).toBeVisible();
});

// Live-only, opt-in (spends shared-model quota): E2E_SHARED_MODEL=1 E2E_BASE_URL=... npx playwright test -g "shared model"
test("shared model run: model-planned tool calls, validated matches", async ({ page }) => {
  test.skip(!process.env.E2E_SHARED_MODEL, "opt-in: uses the shared model gateway");
  test.setTimeout(150_000);
  await page.goto("/#/?brief=BR-1001");
  await page.getByTestId("run-agent").click();
  await expect(page.getByTestId("trace")).toBeVisible({ timeout: 120_000 });
  await expect(page.getByTestId("engine-note")).toBeVisible();
  const note = await page.getByTestId("engine-note").innerText();
  if (note.includes("Shared model (no key")) {
    await expect(page.getByTestId("trace")).toContainText("extract_requirements");
    await expect(page.getByTestId("trace")).toContainText("select_matches");
  }
  await expect(page.getByTestId("trace")).toContainText("search_projects");
  expect(await page.getByTestId("match").count()).toBeLessThanOrEqual(3);
});
