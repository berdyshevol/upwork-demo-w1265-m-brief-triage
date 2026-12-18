import { expect, type Page } from "@playwright/test";

export async function openBrief(page: Page, id: string) {
  await page.goto(`/#/?brief=${id}`);
  await expect(page.getByTestId("brief-panel")).toContainText(id);
}

/** Runs the agent with the deterministic engine so assertions do not depend on the shared model's wording or quota. */
export async function runRules(page: Page) {
  await page.getByTestId("engine").selectOption("rules");
  await page.getByTestId("run-agent").click();
  await expect(page.getByTestId("trace")).toBeVisible();
}
