import { expect, test, type Page } from "@playwright/test";
import { PASSWORD_MODE, signInAs } from "./helpers";

const SLUG = "harbor";
const PROFILE = "Harbor booking history";
const RESTORE_TIMEOUT = 120_000;

/** If Harbor's workspace is empty, restore the demo data and wait until it is back. */
async function restoreIfEmpty(page: Page): Promise<void> {
  await page.goto("/admin/workspace");
  await expect(page.getByTestId("workspace-counts")).toBeVisible();
  const restore = page.getByRole("button", { name: "Restore demo data" });
  if (await restore.isEnabled()) {
    await restore.click();
    await expect(page.getByTestId("workspace-outcome")).toContainText("Demo data restored", {
      timeout: RESTORE_TIMEOUT,
    });
  }
}

test.describe("workspace reset and restore", () => {
  test.skip(
    PASSWORD_MODE && process.env.E2E_ALLOW_MUTATION !== "1",
    "Changes data: against a hosted demo it runs only with E2E_ALLOW_MUTATION=1.",
  );
  test.describe.configure({ mode: "serial", timeout: 4 * RESTORE_TIMEOUT });

  // Harbor must be left restored whatever happens in the test.
  test.afterAll(async ({ browser }, testInfo) => {
    const { baseURL } = testInfo.project.use;
    const context = await browser.newContext(baseURL ? { baseURL } : {});
    try {
      const page = await context.newPage();
      await signInAs(page, "harbor-admin");
      await restoreIfEmpty(page);
    } finally {
      await context.close();
    }
  });

  test("a Harbor admin resets the workspace and restores the demo data", async ({ page }) => {
    await signInAs(page, "harbor-admin");
    try {
      await page.getByRole("link", { name: "Workspace" }).click();
      await expect(page.getByRole("heading", { level: 1, name: "Workspace" })).toBeVisible();
      await expect(page.getByTestId("decision-allowance")).toContainText("decision-model calls");

      const reset = page.getByRole("button", { name: "Reset workspace" });
      await expect(reset).toBeDisabled();
      const confirm = page.getByLabel(`Type ${SLUG} to confirm`);
      await confirm.fill("harbo");
      await expect(reset).toBeDisabled();
      await confirm.fill(SLUG);
      await expect(reset).toBeEnabled();
      await reset.click();

      const outcome = page.getByTestId("workspace-outcome");
      await expect(outcome).toContainText("Workspace reset. Deleted");
      const counts = page.getByTestId("workspace-counts");
      await expect(counts.locator("dd")).toHaveText(["0", "0", "0"]);

      await page.getByRole("link", { name: "Profiles" }).click();
      await expect(page.getByText("No profiles yet")).toBeVisible();

      await page.getByRole("link", { name: "Audit log" }).click();
      await expect(page.locator("table.audit tbody tr").first()).toContainText("workspace.reset");

      await page.getByRole("link", { name: "Workspace" }).click();
      const restore = page.getByRole("button", { name: "Restore demo data" });
      await expect(restore).toBeEnabled();
      await restore.click();
      await expect(outcome).toContainText("Demo data restored", { timeout: RESTORE_TIMEOUT });

      await page.getByRole("link", { name: "Profiles" }).click();
      await expect(page.locator("table.profiles").getByRole("link", { name: PROFILE })).toBeVisible();
    } finally {
      await restoreIfEmpty(page);
    }
  });
});
