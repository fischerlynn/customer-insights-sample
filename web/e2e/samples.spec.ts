import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { PASSWORD_MODE, signInAs } from "./helpers";

// Uploading and building change data, so against a hosted demo (password mode)
// that part runs only when E2E_ALLOW_MUTATION=1.
const MAY_MUTATE = !PASSWORD_MODE || process.env.E2E_ALLOW_MUTATION === "1";
const PLANTED_TRAIT = "Placed most orders through the kiosk channel";

test("an Orchard admin tries the planted-trait file and the profile finds the trait", async ({ page }) => {
  test.setTimeout(180_000);
  await signInAs(page, "orchard-admin");

  // The footer names the commits of the running web and API images.
  const stamp = page.getByTestId("build-stamp");
  await expect(stamp).toBeVisible();
  await expect(stamp).toHaveText(/web \S+ · api \S+/);
  await expect(stamp).not.toContainText("api unknown");
  await expect(stamp).toHaveAttribute("title", /commit each running image was built from/);

  // The Try it page describes the file and what to expect, and points admins to the upload form.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Try it" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Try it with sample files" })).toBeVisible();
  const item = page.getByTestId("sample-planted-trait");
  await expect(item.getByRole("heading", { name: /Planted trait/ })).toBeVisible();
  await expect(item).toContainText("What it tests");
  await expect(item).toContainText("Expected result");
  await expect(item).toContainText(PLANTED_TRAIT);
  await expect(page.getByTestId("samples-upload-hint").getByRole("link", { name: "Profiles" })).toBeVisible();

  const downloading = page.waitForEvent("download");
  await item.getByRole("button", { name: "Download planted-trait.csv" }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe("planted-trait.csv");
  const csv = await readFile(await download.path());
  expect(csv.subarray(0, 50).toString("utf8")).toMatch(/^customer_ref,occurred_at,amount,category,channel\n/);

  test.skip(!MAY_MUTATE, "password mode: uploading needs E2E_ALLOW_MUTATION=1");

  // Upload it as a new dataset and build a profile from it.
  await page.getByTestId("samples-upload-hint").getByRole("link", { name: "Profiles" }).click();
  const name = `planted-trait e2e ${String(Date.now())}`;
  const form = page.getByRole("form", { name: "Upload a dataset" });
  await form.getByLabel("CSV file").setInputFiles({ name: "planted-trait.csv", mimeType: "text/csv", buffer: csv });
  await form.getByLabel("Dataset name").fill(name);
  await form.getByRole("button", { name: "Upload" }).click();
  await expect(page.getByRole("status").filter({ hasText: `“${name}” was accepted.` })).toBeVisible({ timeout: 60_000 });

  const row = page.locator("table.datasets tbody tr").filter({ hasText: name });
  await row.getByRole("button", { name: "Build profile" }).click();
  // The build streams its stages into the row's live panel, which links to the stored profile.
  const panel = row.getByRole("region", { name: "Live build" });
  await panel.getByRole("link", { name: "Open the profile" }).click({ timeout: 120_000 });
  await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]{36}$/);

  // The planted trait is reported, with a lift close to the planted factor of 3.
  const trait = page.locator("table.traits tbody tr").filter({ hasText: PLANTED_TRAIT });
  await expect(trait).toBeVisible();
  await expect(trait.locator(".lift__value")).toHaveText(/^×(2\.9\d|3\.0\d)$/);
});
