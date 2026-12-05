import { expect, test } from "@playwright/test";
import { signInAs } from "./helpers";

test("one tenant cannot open another tenant's profile by its id", async ({ browser, baseURL }) => {
  // A context made by hand does not inherit the configured base URL.
  const contextOptions = baseURL ? { baseURL } : {};

  // Harbor's own admin finds the address of a Harbor profile.
  const harbor = await browser.newContext(contextOptions);
  const harborPage = await harbor.newPage();
  await signInAs(harborPage, "harbor-admin");
  await harborPage.locator("table.profiles tbody tr").first().getByRole("link").click();
  await expect(harborPage).toHaveURL(/\/profiles\/[0-9a-f-]+$/);
  const profilePath = new URL(harborPage.url()).pathname;
  await expect(harborPage.locator("section.gate[data-method]")).toBeVisible();
  await harbor.close();

  // An Orchard user asks for the same address. The API answers exactly as it
  // would for a profile that does not exist.
  const orchard = await browser.newContext(contextOptions);
  const page = await orchard.newPage();
  await signInAs(page, "orchard-analyst");
  await expect(page.getByTestId("tenant-name")).toHaveText("Orchard Demo Retail");
  const apiResponse = page.waitForResponse(
    (response) => response.url().includes("/api/") && response.url().includes(profilePath),
  );
  await page.goto(profilePath);
  expect((await apiResponse).status()).toBe(404);
  await expect(page.getByRole("alert")).toContainText("The profile could not be loaded");
  await expect(page.locator("section.gate[data-method]")).toHaveCount(0);
  await orchard.close();
});
