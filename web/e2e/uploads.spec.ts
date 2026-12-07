import { expect, test } from "@playwright/test";
import { signInAs } from "./helpers";
import {
  MAY_MUTATE,
  NO_MUTATION,
  buildAndOpen,
  datasetRow,
  profileStatus,
  sampleCsv,
  uniqueName,
  uploadFile,
} from "./journeys";

// Every upload adds a dataset, so against a hosted demo these run only when mutation is allowed.
test.skip(!MAY_MUTATE, NO_MUTATION);

const REJECTED_NO_ROWS = "was rejected. No rows were stored.";

test("contains-identifiers.csv is rejected with its reasons and no rows", async ({ page }) => {
  await signInAs(page, "orchard-admin");
  const csv = await sampleCsv(page, "contains-identifiers");
  const name = uniqueName("contains-identifiers");
  const result = await uploadFile(page, { name: "contains-identifiers.csv", mimeType: "text/csv", buffer: csv }, name);

  await expect(result).toContainText(`“${name}” ${REJECTED_NO_ROWS}`);
  const reasons = result.getByRole("list", { name: "Reasons the file was rejected" }).getByRole("listitem");
  await expect(reasons.filter({ hasText: "This column name suggests personal data." })).not.toHaveCount(0);
  await expect(reasons.filter({ hasText: "Values shaped like e-mail addresses were found." })).not.toHaveCount(0);

  // The attempt is listed as rejected, with no rows and nothing to build.
  const row = datasetRow(page, name);
  await expect(row).toHaveAttribute("data-status", "rejected");
  await expect(row.locator(".pill").first()).toHaveText("Rejected");
  await expect(row.locator("td.num").first()).toHaveText("0");
  await expect(
    row.getByRole("list", { name: "Reasons the file was rejected" }).getByRole("listitem").first(),
  ).toBeVisible();
  await expect(row.getByRole("button", { name: "Build profile" })).toHaveCount(0);
});

test("shuffled-history.csv is accepted and its profile fails the holdout", async ({ page }) => {
  test.setTimeout(300_000);
  await signInAs(page, "orchard-admin");
  const csv = await sampleCsv(page, "shuffled-history");
  const name = uniqueName("shuffled-history");
  const result = await uploadFile(page, { name: "shuffled-history.csv", mimeType: "text/csv", buffer: csv }, name);

  await expect(result).toContainText(`“${name}” was accepted.`);
  const row = datasetRow(page, name);
  await expect(row).toHaveAttribute("data-status", "accepted");
  const rows = Number((await row.locator("td.num").first().innerText()).replace(/\D/g, ""));
  expect(rows).toBeGreaterThan(0);

  await buildAndOpen(page, row);
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  await expect(profileStatus(page)).toHaveText("Failed validation");
  const holdout = page.locator("section.gate[data-passed]");
  await expect(holdout).toHaveAttribute("data-passed", "false");
  await expect(holdout.locator(".gate__verdict .verdict")).toHaveText("Failed");
});

test("a file that is not a CSV gets a message that says what is wrong", async ({ page }) => {
  await signInAs(page, "orchard-admin");
  // The first bytes of a PNG image.
  const png = Buffer.from("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489", "hex");
  const name = uniqueName("not a csv");
  const result = await uploadFile(page, { name: "picture.png", mimeType: "image/png", buffer: png }, name);

  await expect(result).toContainText(`“${name}” ${REJECTED_NO_ROWS}`);
  await expect(result.getByRole("list", { name: "Reasons the file was rejected" })).toContainText(
    "The file must be UTF-8 encoded.",
  );
  await expect(result).toContainText("A file needs exactly these columns");
});

test("a file missing a column gets a message that names the column", async ({ page }) => {
  await signInAs(page, "orchard-admin");
  const lines = (await sampleCsv(page, "clean-sample")).toString("utf8").split(/\r?\n/).filter((line) => line !== "");
  const header = (lines[0] ?? "").split(",");
  const drop = header.indexOf("channel");
  expect(drop).toBeGreaterThanOrEqual(0);
  const csv = lines.map((line) => line.split(",").filter((_, index) => index !== drop).join(",")).join("\n");
  const name = uniqueName("missing channel");
  const result = await uploadFile(page, { name: "missing-channel.csv", mimeType: "text/csv", buffer: Buffer.from(`${csv}\n`) }, name);

  await expect(result).toContainText(`“${name}” ${REJECTED_NO_ROWS}`);
  const missing = result
    .getByRole("list", { name: "Reasons the file was rejected" })
    .getByRole("listitem")
    .filter({ hasText: "A required column is missing." });
  await expect(missing).toHaveCount(1);
  await expect(missing).toContainText("column channel");
  await expect(result).toContainText("customer_ref, occurred_at, amount, category, channel");
});
