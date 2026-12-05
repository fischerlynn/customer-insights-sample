import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";
import { signInAs } from "./helpers";

const DATASET = "Orchard purchase history";
const COLUMNS = "customer_ref,occurred_at,amount,category,channel";

test.describe("dataset export", () => {
  test("an Orchard admin downloads the dataset as the upload CSV", async ({ page }) => {
    await signInAs(page, "orchard-admin");
    const row = page.getByTestId("dataset-accepted").filter({ hasText: DATASET }).first();
    await expect(row).toBeVisible();
    const rowsText = await row.locator("td.num").first().innerText();
    const expectedRows = Number(rowsText.replace(/\D/g, ""));
    expect(expectedRows).toBeGreaterThan(0);

    const downloading = page.waitForEvent("download");
    await row.getByRole("button", { name: `Export ${DATASET} as CSV` }).click();
    const download = await downloading;
    expect(download.suggestedFilename()).toBe("Orchard-purchase-history.csv");
    await expect(row.getByRole("status")).toHaveText("Downloaded Orchard-purchase-history.csv");

    const path = await download.path();
    const lines = (await readFile(path, "utf8")).split("\n").filter((line) => line !== "");
    expect(lines[0]).toBe(COLUMNS);
    expect(lines.length - 1).toBe(expectedRows);
  });

  test("an analyst sees no export control", async ({ page }) => {
    await signInAs(page, "orchard-analyst");
    const row = page.getByTestId("dataset-accepted").filter({ hasText: DATASET }).first();
    await expect(row).toBeVisible();
    await expect(page.getByRole("button", { name: /^Export .* as CSV$/ })).toHaveCount(0);
  });
});
