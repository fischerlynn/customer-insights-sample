import { expect, test, type Locator, type Page } from "@playwright/test";
import { ISSUER_ORIGIN, type DemoUser } from "../e2e/helpers";
import { demoPassword, mainNav, signIn } from "./app";
import { axeProblem, focusState, layoutProblems, settle } from "./checks";
import { Finding, holds, must, STRICT, Walk, type StepControl } from "./recorder";

// Look and feel: every page at four widths, light and dark, with the demo guide open and
// collapsed; two pages at 200% zoom; and one keyboard-only pass from sign-in to a citation's
// evidence. Size and colour scheme change without reloading, as they do for a person.

const ACCOUNT: DemoUser = "orchard-admin";
const WIDTHS = [1440, 1280, 768, 390] as const;
type Width = (typeof WIDTHS)[number];
const HEIGHT: Record<Width, number> = { 1440: 900, 1280: 800, 768: 1024, 390: 844 };
/** axe runs at the widest and the narrowest width only, to keep the part within its time. */
const AXE_WIDTHS: readonly Width[] = [1440, 390];
/** Below this width the main heading must be in view without scrolling. */
const HEADING_WIDTHS: readonly Width[] = [768, 390];
const COMBOS = [
  { theme: "light", guide: "collapsed" },
  { theme: "dark", guide: "collapsed" },
  { theme: "light", guide: "open" },
] as const;
const PAGES = ["profiles", "profile", "customers", "customer", "samples", "audit", "workspace", "notfound"] as const;
type PageName = (typeof PAGES)[number];
/** 200% zoom: the CSS viewport of a 1440 × 900 window, halved. */
const ZOOMED = { width: 720, height: 450 };

let walk: Walk | null = null;

test.beforeAll(({ browserName }) => {
  walk = new Walk("look", browserName);
});

test.afterEach(async () => {
  await walk?.recordMissing("The walk did not reach this step: it stopped or ran out of time at an earlier step.");
});

test.afterAll(() => {
  if (STRICT && walk) {
    const problems = walk.strictProblems();
    expect(problems, problems.join("\n")).toEqual([]);
  }
});

/** Waits until the page shows its main heading and no loading indicator; says so if it never does. */
async function ready(page: Page): Promise<string | null> {
  const heading = page.locator("h1").first();
  const settled = await holds(async () => {
    await expect(heading).toBeVisible({ timeout: 15_000 });
    await expect(page.locator(".state--loading")).toHaveCount(0, { timeout: 15_000 });
  });
  return settled ? null : "The page did not finish loading within 15 seconds.";
}

async function setGuide(page: Page, open: boolean): Promise<string | null> {
  const panel = page.getByTestId("guide-panel");
  if ((await panel.count()) === 0) return "The demo guide panel is not shown, so it could not be opened or collapsed.";
  const expanded = (await panel.getAttribute("data-expanded")) === "true";
  if (expanded !== open) await panel.locator(".guide__toggle").click();
  const changed = await holds(() => expect(panel).toHaveAttribute("data-expanded", String(open)));
  return changed ? null : `The guide's ${open ? "Show" : "Hide"} guide button did not ${open ? "open" : "collapse"} it.`;
}

/** Records layout problems, and axe's when asked, as notes of the step. */
async function inspect(page: Page, control: StepControl, headingInView: boolean, axe: boolean): Promise<void> {
  for (const problem of await layoutProblems(page, { headingInView })) control.note(problem);
  if (axe) {
    const problem = axeProblem(await control.runAxe());
    if (problem) control.note(problem);
  }
}

/** The address of each page this part looks at, found the way a person would find it. */
async function addresses(page: Page): Promise<Record<PageName, string>> {
  await page.goto("/profiles");
  const rows = page.locator("table.profiles tbody tr");
  await must("The Profiles page lists no profile to look at.", () => expect(rows.first()).toBeVisible());
  const published = rows.filter({ has: page.locator(".pill", { hasText: "Published" }) }).first();
  const row = (await published.count()) > 0 ? published : rows.first();
  const profile = (await row.locator("a.cell-title").getAttribute("href")) ?? "/profiles";

  await mainNav(page).getByRole("link", { name: "Customers" }).click();
  const first = page.locator("table.customers tbody a.ref").first();
  await must("The Customers page lists no customer to look at.", () => expect(first).toBeVisible({ timeout: 15_000 }));
  const customer = (await first.getAttribute("href")) ?? "/customers";

  return {
    profiles: "/profiles",
    profile,
    customers: "/customers",
    customer,
    samples: "/samples",
    audit: "/admin/audit",
    workspace: "/admin/workspace",
    notfound: "/no-such-page",
  };
}

test("every page at four widths, in light and dark, with the guide open and collapsed", async ({ page, context }) => {
  test.setTimeout(300_000);
  const recorder = walk!;
  recorder.watch(context, page);
  recorder.plan(
    PAGES.flatMap((name) =>
      COMBOS.flatMap(({ theme, guide }) =>
        WIDTHS.map((width) => ({ id: `look-${name}-${String(width)}-${theme}-${guide}`, account: ACCOUNT })),
      ),
    ),
  );
  await signIn(recorder, page, ACCOUNT);
  const where = await addresses(page);

  for (const name of PAGES) {
    await page.setViewportSize({ width: 1440, height: HEIGHT[1440] });
    await page.goto(where[name]);
    const notReady = await ready(page);
    for (const { theme, guide } of COMBOS) {
      await page.emulateMedia({ colorScheme: theme });
      const guideProblem = await setGuide(page, guide === "open");
      for (const width of WIDTHS) {
        await page.setViewportSize({ width, height: HEIGHT[width] });
        await settle(page);
        await recorder.step(
          `look-${name}-${String(width)}-${theme}-${guide}`,
          ACCOUNT,
          async (control) => {
            if (notReady) control.note(notReady);
            if (guideProblem) control.note(guideProblem);
            await inspect(page, control, HEADING_WIDTHS.includes(width), AXE_WIDTHS.includes(width));
          },
          { axe: false },
        );
      }
    }
  }
});

test("the signed-out home page at four widths, in light and dark", async ({ page, context }) => {
  test.setTimeout(90_000);
  const recorder = walk!;
  recorder.watch(context, page);
  recorder.appLoaded = true;
  const themes = ["light", "dark"] as const;
  recorder.plan(
    themes.flatMap((theme) => WIDTHS.map((width) => ({ id: `look-home-${String(width)}-${theme}-none`, account: "none" }))),
  );
  await page.goto("/");
  const notReady = (await holds(() => expect(page.getByRole("button", { name: "Sign in" })).toBeVisible()))
    ? null
    : "The signed-out home page did not show its Sign in button.";
  for (const theme of themes) {
    await page.emulateMedia({ colorScheme: theme });
    for (const width of WIDTHS) {
      await page.setViewportSize({ width, height: HEIGHT[width] });
      await settle(page);
      await recorder.step(
        `look-home-${String(width)}-${theme}-none`,
        "none",
        async (control) => {
          if (notReady) control.note(notReady);
          await inspect(page, control, HEADING_WIDTHS.includes(width), AXE_WIDTHS.includes(width));
        },
        { axe: false },
      );
    }
  }
});

test("profiles and a profile at 200% zoom", async ({ page, context }) => {
  test.setTimeout(90_000);
  const recorder = walk!;
  recorder.watch(context, page);
  recorder.plan([
    { id: "zoom-profiles", account: ACCOUNT },
    { id: "zoom-profile", account: ACCOUNT },
  ]);
  await signIn(recorder, page, ACCOUNT);
  const where = await addresses(page);
  await page.setViewportSize(ZOOMED);
  for (const name of ["profiles", "profile"] as const) {
    await page.goto(where[name]);
    const notReady = await ready(page);
    await recorder.step(`zoom-${name}`, ACCOUNT, async (control) => {
      if (notReady) control.note(notReady);
      // At 200% a reader still needs the page's heading without hunting for it.
      await inspect(page, control, true, true);
    }, { axe: false });
  }
});

test("keyboard only, from sign-in to a citation's evidence", async ({ page, context }) => {
  test.setTimeout(120_000);
  const recorder = walk!;
  recorder.watch(context, page);
  recorder.plan([{ id: "keyboard", account: ACCOUNT }]);
  recorder.appLoaded = false;

  await recorder.step("keyboard", ACCOUNT, async (control) => {
    const seen = new Set<string>();
    const note = (problem: string) => {
      if (seen.has(problem)) return;
      seen.add(problem);
      control.note(problem);
    };

    /** Presses Tab until `target` has focus, checking at each press that focus is there and visible. */
    const tabTo = async (target: Locator, what: string, max = 90): Promise<void> => {
      await must(`${what} is not on the page.`, () => expect(target).toBeVisible({ timeout: 15_000 }));
      for (let press = 0; press < max; press += 1) {
        await page.keyboard.press("Tab");
        const state = await focusState(page);
        if (state.lost) {
          note(`While tabbing to ${what}, a Tab press left focus on nothing.`);
          continue;
        }
        if (!state.indicator) note(`Keyboard focus on ${state.name} has no visible focus indicator.`);
        if (!state.inView) note(`Keyboard focus moved to ${state.name}, which is not on screen.`);
        if (await target.evaluate((el) => el === document.activeElement)) return;
      }
      throw new Finding(`${what} could not be reached with the Tab key in ${String(max)} presses.`);
    };
    /** After a keyboard action opens a page, focus should be somewhere on it, not on nothing. */
    const afterOpening = async (what: string): Promise<void> => {
      const state = await focusState(page);
      if (state.lost) {
        note(`After opening ${what} with the keyboard, focus was left on nothing, so the next Tab starts again from the top.`);
      }
    };

    await page.goto("/");
    await tabTo(page.getByRole("button", { name: "Sign in" }), "The Sign in button");
    await page.keyboard.press("Enter");
    await must("Pressing Enter on Sign in did not open the sign-in page.", () =>
      page.waitForURL((url) => url.origin === ISSUER_ORIGIN),
    );

    const account = page.getByTestId(`demo-user-${ACCOUNT}`);
    const passwordField = page.getByTestId("demo-password");
    await tabTo(account, `The ${ACCOUNT} account on the sign-in page`);
    if ((await passwordField.count()) > 0) {
      const password = demoPassword(ACCOUNT);
      if (!password) throw new Finding("The sign-in page asks for a password, and this run has none for the account.");
      await page.keyboard.press("Space");
      await tabTo(passwordField, "The password field");
      await page.keyboard.type(password);
    }
    await page.keyboard.press("Enter");
    await must("Signing in with the keyboard did not reach the Profiles page.", async () => {
      await page.waitForURL("**/profiles");
      await expect(page.getByRole("heading", { level: 1, name: "Profiles" })).toBeVisible();
    });
    recorder.appLoaded = true;
    await afterOpening("the Profiles page");

    const rows = page.locator("table.profiles tbody tr");
    await must("The Profiles page lists no profile.", () => expect(rows.first()).toBeVisible());
    const published = rows.filter({ has: page.locator(".pill", { hasText: "Published" }) }).first();
    const link = ((await published.count()) > 0 ? published : rows.first()).locator("a.cell-title");
    await tabTo(link, "The link to the published profile");
    await page.keyboard.press("Enter");
    await must("Pressing Enter on the profile's link did not open the profile.", () =>
      expect(page.locator(".profile-head h1")).toBeVisible({ timeout: 15_000 }),
    );
    await afterOpening("the profile");

    const cite = page.locator("section.summary .claim button.cite").first();
    await tabTo(cite, "The first citation in the written summary", 150);
    await page.keyboard.press("Enter");
    const evidence = page.locator("li.evidence[data-active]");
    await must("Pressing Enter on a citation did not move focus to the evidence record it points to.", () =>
      expect(evidence).toBeFocused(),
    );
    const state = await focusState(page);
    if (!state.indicator) note("The evidence record that receives focus from a citation shows no visible focus indicator.");
    if (!state.inView) note("The evidence record that receives focus from a citation is not scrolled into view.");
  });
});
