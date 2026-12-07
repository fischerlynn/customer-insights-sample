import { expect, test, type Browser, type Page } from "@playwright/test";
import { signInAs, type DemoUser } from "./helpers";
import {
  MAY_MUTATE,
  NO_MUTATION,
  ORCHARD_DATASET,
  apiRequest,
  buildAndOpen,
  datasetRow,
  profileStatus,
  sampleCsv,
  uniqueName,
  uploadFile,
} from "./journeys";

/** A second, independent browser session signed in as another account. */
async function signedInPage(browser: Browser, baseURL: string | undefined, user: DemoUser): Promise<Page> {
  const context = await browser.newContext(baseURL ? { baseURL } : {});
  const page = await context.newPage();
  await signInAs(page, user);
  return page;
}

/** The profile's row in the Profiles list. */
function profileRow(page: Page, path: string) {
  return page.locator("table.profiles tbody tr").filter({ has: page.locator(`a[href="${path}"]`) });
}

test("an analyst has no publish control on any profile", async ({ page }) => {
  await signInAs(page, "harbor-analyst");
  const links = page.locator("table.profiles tbody tr a.cell-title");
  await expect(links.first()).toBeVisible();
  const paths = (await links.evaluateAll((anchors) => anchors.map((a) => a.getAttribute("href") ?? ""))).slice(0, 3);
  for (const path of paths) {
    await page.goto(path);
    await expect(profileStatus(page)).toBeVisible();
    await expect(page.getByRole("button", { name: /publish/i })).toHaveCount(0);
  }
});

test("an admin builds and publishes a profile, and an analyst of the same tenant sees it published", async ({
  page,
  browser,
}, testInfo) => {
  test.skip(!MAY_MUTATE, NO_MUTATION);
  test.setTimeout(300_000);
  await signInAs(page, "orchard-admin");
  const path = await buildAndOpen(page, page.getByTestId("dataset-accepted").filter({ hasText: ORCHARD_DATASET }).first());
  await expect(profileStatus(page)).toHaveText("Validated");

  const analyst = await signedInPage(browser, testInfo.project.use.baseURL, "orchard-analyst");
  try {
    // Before publishing: the analyst sees the same validated profile, with no publish control.
    await analyst.goto(path);
    await expect(profileStatus(analyst)).toHaveText("Validated");
    await expect(analyst.getByRole("button", { name: /publish/i })).toHaveCount(0);

    // The admin publishes, through the confirmation step.
    await page.getByRole("button", { name: "Publish", exact: true }).click();
    await page.getByRole("button", { name: "Confirm publish" }).click();
    await expect(profileStatus(page)).toHaveText("Published");
    await expect(page.locator(".profile-head__meta")).toContainText("Published ");
    await expect(page.getByRole("button", { name: /publish/i })).toHaveCount(0);
    await page.reload();
    await expect(profileStatus(page)).toHaveText("Published");
    await page.goto("/profiles");
    await expect(profileRow(page, path).locator(".pill")).toHaveText("Published");

    // The analyst sees it published, on the profile and in the list.
    await analyst.reload();
    await expect(profileStatus(analyst)).toHaveText("Published");
    await expect(analyst.getByRole("button", { name: /publish/i })).toHaveCount(0);
    await analyst.goto("/profiles");
    await expect(profileRow(analyst, path).locator(".pill")).toHaveText("Published");
  } finally {
    await analyst.context().close();
  }
});

test("a profile that failed its holdout cannot be published", async ({ page }) => {
  test.skip(!MAY_MUTATE, NO_MUTATION);
  test.setTimeout(300_000);
  await signInAs(page, "orchard-admin");
  const csv = await sampleCsv(page, "shuffled-history");
  const name = uniqueName("shuffled-history");
  const result = await uploadFile(page, { name: "shuffled-history.csv", mimeType: "text/csv", buffer: csv }, name);
  await expect(result).toContainText(`“${name}” was accepted.`);

  const path = await buildAndOpen(page, datasetRow(page, name));
  await expect(profileStatus(page)).toHaveText("Failed validation");
  await expect(page.locator("section.gate[data-passed]").locator(".gate__verdict .verdict")).toHaveText("Failed");
  await expect(page.locator(".profile-head")).toContainText("failed its holdout test and cannot be published");
  await expect(page.getByRole("button", { name: /publish/i })).toHaveCount(0);

  // The API refuses too, and the profile stays unpublished.
  const id = path.split("/").pop() ?? "";
  const refused = await apiRequest(page, "POST", `/profiles/${id}/publish`);
  expect(refused.status()).toBe(409);
  await page.reload();
  await expect(profileStatus(page)).toHaveText("Failed validation");
});
