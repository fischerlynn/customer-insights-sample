import { expect, test } from "@playwright/test";
import { signInAs } from "./helpers";

test("a Harbor admin sees the rejected upload and the rule winning", async ({ page }) => {
  await signInAs(page, "harbor-admin");
  await expect(page.getByTestId("tenant-name")).toHaveText("Harbor Demo Travel");

  // The rejected dataset, with the privacy gate's reasons.
  const rejected = page.getByTestId("dataset-rejected").first();
  await expect(rejected).toBeVisible();
  await expect(rejected.locator(".pill")).toHaveText("Rejected");
  const reasons = rejected.getByRole("list", { name: "Reasons the file was rejected" }).getByRole("listitem");
  await expect(reasons.first()).toBeVisible();
  expect(await reasons.count()).toBeGreaterThan(0);

  // Admins get the upload form.
  await expect(page.getByRole("form", { name: "Upload a dataset" })).toBeVisible();

  // The profile's promising method is the rule (computed), not the learned model.
  const profileRow = page.locator("table.profiles tbody tr").first();
  await expect(profileRow.locator(".tier")).toHaveAttribute("data-tier", "computed");
  await profileRow.getByRole("link").click();
  const card = page.locator("section.gate[data-method]");
  await expect(card).toHaveAttribute("data-method", "computed");
  await expect(card).toContainText("The rule is used.");
  await expect(card.locator("tr[data-used]")).toContainText("Rule");

  // Harbor's profile is validated but unpublished, so an admin may publish it.
  await expect(page.getByRole("button", { name: "Publish" })).toBeVisible();
});
