import { expect, test } from "@playwright/test";
import { PASSWORD_MODE, signInAs } from "./helpers";

// Building adds a profile, so against a hosted demo it runs only when mutation is allowed.
test.skip(
  PASSWORD_MODE && process.env.E2E_ALLOW_MUTATION !== "1",
  "changes data: set E2E_ALLOW_MUTATION=1 to run against a hosted demo",
);

test("a Harbor admin follows a build live, then reads its stored timeline", async ({ page }) => {
  await signInAs(page, "harbor-admin");

  const row = page.getByTestId("dataset-accepted").filter({ hasText: "Harbor booking history" }).first();
  await row.getByRole("button", { name: "Build profile" }).click();

  const panel = row.getByTestId("live-build");
  const liveStages = panel.getByRole("list", { name: "Live build stages" });
  await expect(liveStages).toHaveAttribute("aria-live", "polite");
  await expect(liveStages.locator("li.build-stage").nth(3)).toBeVisible({ timeout: 30_000 });
  await expect(liveStages.locator('li.build-stage[data-stage="dataset"]')).toContainText("Rows");
  await expect(panel.getByRole("status")).toContainText("Build succeeded", { timeout: 60_000 });
  expect(await liveStages.locator("li.build-stage").count()).toBeGreaterThanOrEqual(4);

  await panel.getByRole("link", { name: "Open the profile" }).click();
  await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "How this profile was built" })).toBeVisible();
  const stored = page.getByRole("list", { name: "Build stages" });
  const stages = stored.locator("li.build-stage");
  await expect(stages).toHaveCount(8);
  await expect(stages.first()).toContainText("Dataset read");
  await expect(stages.first()).toContainText("Done");
  await expect(stages.last()).toContainText("Profile stored");
  const sentences = stored.getByRole("list", { name: "Summary sentences and their checks" }).locator("li.build-sentence");
  await expect(sentences.first()).toBeVisible();
  await expect(sentences.first().getByRole("list", { name: "Checks for sentence 1" }).getByRole("listitem")).toHaveCount(4);
  await expect(sentences.first()).toContainText("Decision score");
});
