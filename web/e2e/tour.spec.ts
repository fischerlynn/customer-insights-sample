import { expect, test, type Locator, type Page } from "@playwright/test";
import { PASSWORD_MODE, signInAs } from "./helpers";

// Follows the demo guide step by step through its own "Take me there" links, so the
// guide cannot drift from the app without this failing. Building a profile changes
// data, so against a hosted demo (password mode) that step runs only when E2E_ALLOW_MUTATION=1.
const MAY_MUTATE = !PASSWORD_MODE || process.env.E2E_ALLOW_MUTATION === "1";
const DATASET = "Orchard purchase history";

function guide(page: Page): Locator {
  return page.getByRole("complementary", { name: "Demo guide" });
}

function guideStep(page: Page, id: string): Locator {
  return guide(page).getByTestId(`guide-step-${id}`);
}

async function takeMeThere(page: Page, id: string): Promise<Locator> {
  const step = guideStep(page, id);
  await step.getByRole("link", { name: "Take me there" }).click();
  return step;
}

async function tickByHand(step: Locator): Promise<void> {
  await step.getByRole("checkbox").check();
  await expect(step).toContainText("Done");
}

test("a visitor follows the demo guide from start to finish", async ({ page }) => {
  test.setTimeout(240_000);
  await signInAs(page, "orchard-admin");

  // The guide is a labelled side panel, not a dialog, and says what it does not prove.
  const panel = guide(page);
  await expect(panel).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(panel).toContainText("None of this is strict proof");
  await expect(panel).toContainText("run the public repository locally");
  await expect(panel.getByRole("list", { name: "Demo guide steps" }).getByRole("listitem")).toHaveCount(9);

  // 1. Who you are signed in as, and which tenant.
  let step = await takeMeThere(page, "signed-in");
  await expect(page).toHaveURL(/\/profiles$/);
  await expect(page.getByTestId("tenant-name")).toHaveText("Orchard Demo Retail");
  await expect(step.getByRole("checkbox")).toBeChecked();

  // 2. The published summary: every sentence cites evidence; a citation leads to it.
  step = await takeMeThere(page, "summary");
  await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]{36}$/);
  const profilePath = new URL(page.url()).pathname;
  await expect(page.locator(".profile-head .pill")).toHaveText("Published");
  const summary = page.locator("section.summary");
  const claims = summary.locator(".claim");
  await expect(claims.first()).toBeVisible();
  for (const claim of await claims.all()) {
    await expect(claim.locator("button.cite").first()).toBeVisible();
  }
  await summary.locator(".claim button.cite").first().click();
  await expect(page.locator("li.evidence[data-active]")).toBeFocused();
  await expect(step.getByRole("checkbox")).toBeChecked();

  // 3. The stored build record: four checks per sentence and the decision score.
  step = await takeMeThere(page, "build-record");
  await expect(page).toHaveURL(`${profilePath}#build-timeline-heading`);
  const heading = page.locator("#build-timeline-heading");
  await expect(heading).toBeInViewport();
  const sentence = page
    .getByRole("list", { name: "Summary sentences and their checks" })
    .locator("li.build-sentence")
    .first();
  await expect(sentence.getByRole("list", { name: "Checks for sentence 1" }).getByRole("listitem")).toHaveCount(4);
  await expect(sentence).toContainText("Decision score");
  await tickByHand(step);

  // 4. The privacy gate is checked below in the Harbor tenant, which holds the rejected upload.

  // 5. Export the data as an admin.
  step = await takeMeThere(page, "export");
  await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
  const row = page.getByTestId("dataset-accepted").filter({ hasText: DATASET }).first();
  const downloading = page.waitForEvent("download");
  await row.getByRole("button", { name: `Export ${DATASET} as CSV` }).click();
  expect((await downloading).suggestedFilename()).toBe("Orchard-purchase-history.csv");
  await tickByHand(step);

  // 6. Build a profile and watch the stages arrive live.
  step = await takeMeThere(page, "live-build");
  await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
  if (MAY_MUTATE) {
    await row.getByRole("button", { name: "Build profile" }).click();
    const live = row.getByRole("region", { name: "Live build" });
    await expect(live.getByRole("list", { name: "Live build stages" }).locator("li.build-stage").first()).toBeVisible({
      timeout: 30_000,
    });
    await expect(live.getByRole("link", { name: "Open the profile" })).toBeVisible({ timeout: 120_000 });
  } else {
    await expect(row.getByRole("button", { name: "Build profile" })).toBeVisible();
  }
  await tickByHand(step);

  // 7. The experiments on Try it: a planted trait, and shuffled history that fails the holdout.
  step = await takeMeThere(page, "experiments");
  await expect(page.getByRole("heading", { level: 1, name: "Try it with sample files" })).toBeVisible();
  await expect(page.getByTestId("sample-planted-trait")).toContainText("Expected result");
  await expect(page.getByTestId("sample-shuffled-history")).toContainText("fails its holdout test");
  await expect(step.getByRole("checkbox")).toBeChecked();

  // 8. The audit log: the chain verifies, and the step ticks itself.
  step = await takeMeThere(page, "audit-chain");
  await expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible();
  await expect(step.getByRole("checkbox")).not.toBeChecked();
  await page.getByRole("button", { name: "Verify chain" }).click();
  await expect(page.getByTestId("verify-result")).toHaveAttribute("data-valid", "true");
  await expect(step.getByRole("checkbox")).toBeChecked();

  // 9. The profile's address, then sign out and try it as the other tenant: not found.
  step = await takeMeThere(page, "other-tenant");
  await expect(page).toHaveURL(new RegExp(`${profilePath}$`));
  await tickByHand(step);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();

  await signInAs(page, "harbor-admin");
  await expect(page.getByTestId("tenant-name")).toHaveText("Harbor Demo Travel");
  // Progress is kept in the browser across the sign-out.
  await expect(guide(page)).toContainText("of 9 steps done");
  await expect(guideStep(page, "other-tenant").getByRole("checkbox")).toBeChecked();
  const apiResponse = page.waitForResponse(
    (response) => response.url().includes("/api/") && response.url().includes(profilePath),
  );
  await page.goto(profilePath);
  expect((await apiResponse).status()).toBe(404);
  await expect(page.getByRole("alert")).toContainText("The profile could not be loaded");

  // 4. The privacy gate: Harbor's upload with identifiers was rejected, with its reasons.
  step = await takeMeThere(page, "privacy-gate");
  await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
  const rejected = page.getByTestId("dataset-rejected").first();
  await expect(rejected.locator(".pill")).toHaveText("Rejected");
  await expect(rejected.getByRole("list", { name: "Reasons the file was rejected" }).getByRole("listitem").first()).toBeVisible();
  await tickByHand(step);
  await expect(guide(page)).toContainText("9 of 9 steps done");

  // The guide collapses and stays collapsed after a reload.
  await guide(page).getByRole("button", { name: "Hide guide" }).click();
  await expect(guide(page).getByRole("list", { name: "Demo guide steps" })).toBeHidden();
  await page.reload();
  await expect(guide(page).getByRole("button", { name: "Show guide" })).toHaveAttribute("aria-expanded", "false");
});
