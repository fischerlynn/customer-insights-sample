import { expect, test, type Page } from "@playwright/test";
import { signInAs } from "./helpers";
import { MAY_MUTATE, NO_MUTATION, ORCHARD_DATASET, buildAndOpen, profileStatus } from "./journeys";

// A profile's written summary must be the model's text that passed every check. When the
// decision model rejects the text, the page falls back to a fixed template; that must fail here.

async function expectModelSummaryPassed(page: Page): Promise<void> {
  const summary = page.locator("section.summary");
  await expect(summary.getByRole("heading", { name: "Written summary" })).toBeVisible();
  await expect(summary).toHaveAttribute("data-source", "llm");

  // No template notice of any kind.
  await expect(summary.locator(".notice")).toHaveCount(0);
  await expect(summary.getByRole("note")).toHaveCount(0);
  await expect(summary).not.toContainText("fixed template");
  await expect(summary).not.toContainText("Filled in from a template");

  // Validation passed, with every check passed.
  const checks = summary.locator("details.checks");
  const head = checks.locator("summary");
  await expect(head).toHaveText(/^Validation passed \((\d+) of \1 checks passed\)$/);
  const counted = /\((\d+) of/.exec(await head.innerText());
  const total = Number(counted?.[1] ?? "0");
  expect(total).toBeGreaterThan(0);

  await head.click();
  const rows = checks.locator("tbody tr");
  await expect(rows).toHaveCount(total);
  for (const row of await rows.all()) {
    const verdict = row.locator(".verdict");
    await expect(verdict).toHaveText("Passed");
    await expect(verdict).toHaveAttribute("data-passed", "true");
  }

  // The summary says something, and every sentence cites evidence.
  const claims = summary.locator(".claim");
  await expect(claims.first()).toBeVisible();
  for (const claim of await claims.all()) {
    await expect(claim.locator("button.cite").first()).toBeVisible();
  }
}

test("the seeded published profile's summary is model text that passed every check", async ({ page }) => {
  await signInAs(page, "orchard-analyst");
  const seeded = page
    .locator("table.profiles tbody tr")
    .filter({ hasText: "by seed" })
    .filter({ has: page.locator(".pill", { hasText: "Published" }) })
    .first();
  await seeded.getByRole("link", { name: ORCHARD_DATASET }).click();
  await expect(page.getByRole("heading", { level: 1, name: ORCHARD_DATASET })).toBeVisible();
  await expect(profileStatus(page)).toHaveText("Published");
  await expectModelSummaryPassed(page);
});

test("a freshly built profile's summary is model text that passed every check", async ({ page }) => {
  test.skip(!MAY_MUTATE, NO_MUTATION);
  test.setTimeout(240_000);
  await signInAs(page, "orchard-admin");
  await buildAndOpen(page, page.getByTestId("dataset-accepted").filter({ hasText: ORCHARD_DATASET }).first());
  await expect(page.getByRole("heading", { level: 1, name: ORCHARD_DATASET })).toBeVisible();
  await expectModelSummaryPassed(page);
});
