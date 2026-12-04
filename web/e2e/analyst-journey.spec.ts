import { expect, test } from "@playwright/test";
import { signInAs } from "./helpers";

test("an analyst reads the published profile and a customer's insight", async ({ page }) => {
  await signInAs(page, "orchard-analyst");
  await expect(page.getByTestId("tenant-name")).toHaveText("Orchard Demo Retail");

  // The published profile.
  const publishedRow = page.locator("table.profiles tbody tr").filter({ has: page.locator(".pill", { hasText: "Published" }) });
  await publishedRow.first().getByRole("link").click();
  await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]+$/);

  // The summary has at least one citation, and the citation leads to its evidence.
  const summary = page.locator("section.summary");
  await expect(summary.getByRole("heading", { name: "Written summary" })).toBeVisible();
  const chips = summary.locator(".claim button.cite");
  await expect(chips.first()).toBeVisible();
  expect(await chips.count()).toBeGreaterThan(0);
  await chips.first().click();
  const active = page.locator("li.evidence[data-active]");
  await expect(active).toHaveCount(1);
  await expect(active).toBeFocused();
  await expect(active).toBeInViewport();

  // Customers: search narrows the list and is kept in the URL.
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Customers" }).click();
  const firstRef = page.locator("table.customers tbody tr a.ref").first();
  await expect(firstRef).toBeVisible();
  const ref = (await firstRef.textContent())?.trim() ?? "";
  expect(ref).toMatch(/^c_[0-9a-z]+$/);
  const fragment = ref.slice(0, 7);
  await page.getByRole("searchbox", { name: "Search customer ref" }).fill(fragment);
  await expect(page).toHaveURL(new RegExp(`[?&]q=${fragment}`));
  await expect(page.locator("table.customers tbody tr a.ref").filter({ hasText: ref })).toBeVisible();

  // Customer detail: insight score and its cited evidence.
  await page.getByRole("link", { name: ref, exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: ref })).toBeVisible();
  await expect(page.getByTestId("insight-score")).toHaveText(/^\d{1,3}$/);
  const insight = page.locator("section.insight");
  await expect(insight.getByRole("heading", { name: "Cited evidence" })).toBeVisible();
  await expect(insight.locator("li.evidence").first()).toBeVisible();
});
