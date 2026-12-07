import { expect, test, type Locator, type Page } from "@playwright/test";
import { signInAs } from "./helpers";

interface Box {
  x: number;
  y: number;
  width: number;
  height: number;
}

async function box(locator: Locator): Promise<Box> {
  const found = await locator.boundingBox();
  if (!found) throw new Error("element has no box");
  return found;
}

function overlap(a: Box, b: Box): boolean {
  const wide = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x);
  const high = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y);
  return wide > 0 && high > 0;
}

async function openProfile(page: Page): Promise<string> {
  await page.goto("/profiles");
  const link = page.locator("table.profiles tbody a.cell-title").first();
  await expect(link).toBeVisible();
  const href = (await link.getAttribute("href")) ?? "/profiles";
  await page.goto(href);
  await expect(page.locator(".profile-head h1")).toBeVisible();
  return href;
}

async function setGuideOpen(page: Page): Promise<void> {
  const panel = page.getByTestId("guide-panel");
  await expect(panel).toBeVisible();
  if ((await panel.getAttribute("data-expanded")) !== "true") await panel.locator(".guide__toggle").click();
  await expect(panel).toHaveAttribute("data-expanded", "true");
}

async function sidewaysScroll(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

test.describe("page layout", () => {
  test("with the guide open, the profile's side cards never cover its summary or traits table", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await signInAs(page, "orchard-analyst");
    await openProfile(page);
    await setGuideOpen(page);

    const summary = page.locator("section.summary");
    const traits = page.locator(".table-wrap:has(> table.traits)");
    const cards = page.locator(".profile-grid__side > *");
    await expect(cards).toHaveCount(3);

    for (const width of [1280, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      const main = [await box(summary), await box(traits)];
      for (const card of await cards.all()) {
        const side = await box(card);
        for (const part of main) {
          expect(overlap(side, part), `a side card overlaps the main column at ${String(width)} px`).toBe(false);
        }
      }
    }
  });

  test("small screens do not scroll sideways", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await signInAs(page, "orchard-admin");
    const profile = await openProfile(page);

    for (const path of ["/profiles", profile]) {
      await page.goto(path);
      await expect(page.locator("h1").first()).toBeVisible();
      for (const width of [768, 390]) {
        await page.setViewportSize({ width, height: 900 });
        expect(await sidewaysScroll(page), `${path} scrolls sideways at ${String(width)} px`).toBeLessThanOrEqual(0);
      }
      await page.setViewportSize({ width: 1440, height: 900 });
    }
  });
});
