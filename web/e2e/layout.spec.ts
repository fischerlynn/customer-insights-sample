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

  test("below 1024 px the open guide lists its steps top to bottom and its first step is in view", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await signInAs(page, "orchard-analyst");
    await page.goto("/profiles");
    await expect(page.locator("h1").first()).toBeVisible();
    await setGuideOpen(page);

    const body = page.getByTestId("guide-panel").locator(".guide__body");
    const first = page.getByTestId("guide-panel").locator(".guide-step").first();
    for (const width of [390, 768]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1024 });
      await body.evaluate((element) => {
        element.scrollTop = 0;
      });
      const sideways = await body.evaluate((element) => element.scrollWidth - element.clientWidth);
      expect(sideways, `the guide scrolls sideways at ${String(width)} px`).toBeLessThanOrEqual(0);
      const step = await box(first);
      const visible = await box(body);
      expect(step.x, `the first step starts left of the screen at ${String(width)} px`).toBeGreaterThanOrEqual(0);
      expect(step.x + step.width, `the first step runs off the screen at ${String(width)} px`).toBeLessThanOrEqual(width);
      expect(step.y, `the first step is above the guide's visible area at ${String(width)} px`).toBeGreaterThanOrEqual(visible.y);
      expect(step.y, `the first step is below the guide's visible area at ${String(width)} px`).toBeLessThan(visible.y + visible.height);
      expect(step.x).toBeGreaterThanOrEqual(visible.x);
      expect(step.x + step.width).toBeLessThanOrEqual(visible.x + visible.width);
    }
  });

  test("nothing inside a profile-page card extends past the card", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await signInAs(page, "orchard-analyst");
    await openProfile(page);
    const panel = page.getByTestId("guide-panel");

    for (const open of [true, false]) {
      if ((await panel.getAttribute("data-expanded")) !== String(open)) await panel.locator(".guide__toggle").click();
      await expect(panel).toHaveAttribute("data-expanded", String(open));
      for (const width of [390, 768, 1280, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        const spills = await page.locator("main .panel").evaluateAll((cards) =>
          cards.flatMap((card) => {
            const outer = card.getBoundingClientRect();
            const name: string = card.querySelector("h2")?.textContent.trim() ?? card.tagName;
            return Array.from(card.querySelectorAll<HTMLElement>("*"))
              .filter((element) => {
                if (element.closest(".visually-hidden")) return false;
                const inner = element.getBoundingClientRect();
                if (inner.width <= 1 || inner.height <= 1) return false;
                // Inside a scrolling box within the card (a wide table), overflow is scrolled, not spilled.
                for (let up = element.parentElement; up && up !== card; up = up.parentElement) {
                  if (getComputedStyle(up).overflowX !== "visible") return false;
                }
                return inner.left < outer.left - 0.5 || inner.right > outer.right + 0.5;
              })
              .map((element) => `${name}: <${element.tagName.toLowerCase()} class="${element.getAttribute("class") ?? ""}">`);
          }),
        );
        expect(spills, `guide ${open ? "open" : "closed"}, ${String(width)} px`).toEqual([]);
      }
      await page.setViewportSize({ width: 1440, height: 900 });
    }
  });
});
