import { execFileSync } from "node:child_process";
import { expect, test, type Page } from "@playwright/test";
import type { DemoUser } from "../e2e/helpers";
import { demoPassword, isAdmin, PROFILE_API_PATH, PROFILE_PATH, signIn, statusTheStepNames, TENANT } from "./app";
import { Finding, NotApplicable, STRICT, Walk, type StepControl } from "./recorder";

// The browsers part in Firefox: the demo guide walked as orchard-admin, recording into
// $WALK_OUT/browsers/ under the same step ids as the guide part.
// After sign-in this walk uses no Playwright locators or expect(): in Playwright 1.65.2's
// Firefox 159 the page process crashed (signal 11) when the guide walk used them after sign-in,
// while finding elements with page.evaluate and clicking with the mouse has been stable.
// The cause of the crash is not known.

// No core dump files in the work tree: the browser this worker starts inherits this limit.
try {
  execFileSync("prlimit", [`--pid=${String(process.pid)}`, "--core=0"], { stdio: "ignore" });
} catch {
  // Without prlimit the run's own core limit applies.
}

const ACCOUNT: DemoUser = "orchard-admin";
const OTHER_TENANT: DemoUser = "harbor-admin";
const FALLBACK_STEP_COUNT = 9;
/** Whether axe runs after each step. */
const RUN_AXE = true;

let walk: Walk | null = null;

const pause = (page: Page, ms: number): Promise<void> => page.waitForTimeout(ms);

interface Target {
  selector: string;
  /** When set, the first match whose trimmed text is exactly this. */
  text?: string;
}

interface Shown {
  path: string;
  hash: string;
  h1: string;
}

/** The address and the visible top-level heading, read from the page itself. */
function shown(page: Page): Promise<Shown> {
  return page.evaluate(() => {
    const visible = Array.from(document.querySelectorAll("h1")).find((h1) => h1.getClientRects().length > 0);
    return {
      path: window.location.pathname,
      hash: window.location.hash,
      h1: (visible?.textContent ?? "").replace(/\s+/g, " ").trim(),
    };
  });
}

/** What a check in the page is given. */
type Arg = string;

/** Polls a check in the page with short fixed waits; true once it holds. */
async function until(page: Page, check: (arg: Arg) => boolean, arg: Arg, timeoutMs = 10_000): Promise<boolean> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    if (await page.evaluate(check, arg)) return true;
    if (Date.now() >= deadline) return false;
    await pause(page, 250);
  }
}

async function require(page: Page, plain: string, check: (arg: Arg) => boolean, arg: Arg, timeoutMs?: number): Promise<void> {
  if (!(await until(page, check, arg, timeoutMs))) throw new Finding(plain);
}

/** Scrolls the target into view and returns the centre of its rectangle, or null if it is not there. */
async function pointAt(page: Page, target: Target): Promise<{ x: number; y: number } | null> {
  const measure = (scroll: boolean) =>
    page.evaluate(
      ({ selector, text, scroll }) => {
        const element = Array.from(document.querySelectorAll(selector)).find(
          (candidate) => text === undefined || candidate.textContent.trim() === text,
        );
        if (!element) return null;
        if (scroll) element.scrollIntoView({ block: "center", inline: "nearest" });
        const rect = element.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) return null;
        return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
      },
      { ...target, scroll },
    );
  let point = await measure(true);
  // Smooth scrolling may still be moving the element: wait until its rectangle stays put.
  for (let tries = 0; point && tries < 20; tries += 1) {
    await pause(page, 150);
    const next = await measure(false);
    if (next?.x === point.x && next.y === point.y) return next;
    point = next;
  }
  return point;
}

async function clickOn(page: Page, target: Target, plain: string, timeoutMs = 10_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let point = await pointAt(page, target);
  while (!point && Date.now() < deadline) {
    await pause(page, 250);
    point = await pointAt(page, target);
  }
  if (!point) throw new Finding(plain);
  await page.mouse.click(point.x, point.y);
  await pause(page, 300);
}

const stepItem = (id: string): string => `[data-testid="guide-step-${id}"]`;

async function ticksItself(page: Page, id: string): Promise<void> {
  await require(
    page,
    "The step says it ticks itself, but its Mark as done box stayed empty.",
    (selector) => document.querySelector<HTMLInputElement>(`${selector} input[type="checkbox"]`)?.checked === true,
    stepItem(id),
  );
}

async function onDatasets(page: Page): Promise<void> {
  await require(
    page,
    "Take me there did not open the Datasets section of the Profiles page.",
    () =>
      window.location.pathname === "/profiles" &&
      window.location.hash === "#datasets-heading" &&
      document.querySelector("#datasets-heading") !== null,
    "",
  );
}

/** Signs in on the issuer's page by mouse and keyboard, with no locators. */
async function signInByMouse(page: Page, account: DemoUser): Promise<void> {
  walk!.appLoaded = false;
  await page.goto("/");
  await clickOn(page, { selector: "button", text: "Sign in" }, "The signed-out home page offers no Sign in button.");
  const choice = { selector: `[data-testid="demo-user-${account}"]` };
  await require(page, "The sign-in page does not offer the demo account.", (s) => document.querySelector(s) !== null, choice.selector, 15_000);
  await clickOn(page, choice, "The sign-in page does not offer the demo account.");
  if (await page.evaluate(() => document.querySelector('[data-testid="demo-password"]') !== null)) {
    const secret = demoPassword(account);
    if (!secret) throw new Finding("The sign-in page asks for a password, and this run has none for the account.");
    await clickOn(page, { selector: '[data-testid="demo-password"]' }, "The sign-in page shows no password field.");
    await page.keyboard.type(secret);
    await clickOn(page, { selector: '[data-testid="demo-sign-in"]' }, "The sign-in page shows no sign-in button.");
  }
  await require(
    page,
    `Signing in as ${account} did not reach the Profiles page.`,
    () => window.location.pathname === "/profiles" && Array.from(document.querySelectorAll("h1")).some((h1) => h1.textContent.trim() === "Profiles and datasets"),
    "",
    20_000,
  );
  walk!.appLoaded = true;
}

/** What a reader can check for each step without changing data, keyed by the step's id. */
const FOLLOW: Record<string, (page: Page, control: StepControl) => Promise<void>> = {
  "signed-in": async (page) => {
    await require(
      page,
      "Take me there did not open the Profiles page.",
      () =>
        window.location.pathname === "/profiles" &&
        Array.from(document.querySelectorAll("h1")).find((h1) => h1.getClientRects().length > 0)?.textContent.trim() === "Profiles and datasets",
      "",
    );
    await require(
      page,
      `The top bar does not name the tenant “${TENANT[ACCOUNT]}”.`,
      (name) => document.querySelector('[data-testid="tenant-name"]')?.textContent.trim() === name,
      TENANT[ACCOUNT],
    );
    await require(
      page,
      "The top bar does not show the account with the role “Admin”.",
      () => document.querySelector(".session__role")?.textContent.trim() === "Admin",
      "",
    );
    await ticksItself(page, "signed-in");
  },

  summary: async (page, control) => {
    await require(
      page,
      "Take me there did not open a profile: the tenant seems to have none.",
      (pattern) => new RegExp(pattern).test(window.location.pathname),
      PROFILE_PATH.source,
    );
    await require(
      page,
      "The profile page did not finish loading.",
      () =>
        document.querySelector(".profile-head h1") !== null &&
        document.querySelector("section.summary") !== null &&
        document.querySelector(".gate__verdict") !== null,
      "",
      15_000,
    );
    const at = await shown(page);
    if (at.h1 === "") throw new Finding("The profile page shows no heading naming its dataset.");
    const read = await page.evaluate(() => ({
      status: (document.querySelector(".profile-head .pill")?.textContent ?? "").trim(),
      sentences: document.querySelectorAll("section.summary li.claim").length,
      uncited: Array.from(document.querySelectorAll("section.summary li.claim")).filter(
        (claim) => claim.querySelector("button.cite") === null,
      ).length,
    }));
    await ticksItself(page, "summary");
    const said = statusTheStepNames(
      await page.evaluate(
        (selector) => (document.querySelector(`${selector} .guide-step__what`)?.textContent ?? "").trim(),
        stepItem("summary"),
      ),
    );
    if (said === null) {
      control.note("The step does not say which profile its link opens.");
    } else if (read.status !== said) {
      control.note(`The step says it opens the profile marked “${said}”, but the profile it opens is marked “${read.status}”.`);
    }
    if (read.sentences === 0) throw new Finding("The written summary has no sentences to read.");
    if (read.uncited > 0) {
      control.note(`${String(read.uncited)} summary sentences cite no evidence, though the step says every sentence does.`);
    }
    await clickOn(page, { selector: "section.summary .claim button.cite" }, "The written summary shows no citation to choose.");
    await require(
      page,
      "Choosing a citation did not highlight the evidence record it points to.",
      () => document.activeElement?.matches("li.evidence[data-active]") === true,
      "",
    );
  },

  "build-record": async (page) => {
    await require(
      page,
      "Take me there did not lead to the build record at the foot of the profile.",
      (pattern) =>
        new RegExp(pattern).test(window.location.pathname) &&
        window.location.hash === "#build-timeline-heading" &&
        document.querySelector("#build-timeline-heading") !== null,
      PROFILE_PATH.source,
    );
    await require(
      page,
      "The build record lists no summary sentences.",
      () => document.querySelectorAll("li.build-sentence").length > 0,
      "",
    );
    const sentences = await page.evaluate(() =>
      Array.from(document.querySelectorAll("li.build-sentence")).map((sentence, index) => ({
        checks: sentence.querySelectorAll(`ul[aria-label="Checks for sentence ${String(index + 1)}"] > li`).length,
        scored: sentence.textContent.includes("Decision score"),
      })),
    );
    for (const [index, sentence] of sentences.entries()) {
      if (sentence.checks !== 4) throw new Finding(`Sentence ${String(index + 1)} of the build record does not show four checks.`);
      if (!sentence.scored) throw new Finding(`Sentence ${String(index + 1)} of the build record shows no decision score line.`);
    }
  },

  "privacy-gate": async (page) => {
    await onDatasets(page);
    await until(page, () => document.querySelector('[data-testid="dataset-accepted"]') !== null, "");
    const rejected = await page.evaluate(() => {
      const row = document.querySelector('[data-testid="dataset-rejected"]');
      if (!row) return null;
      return {
        pill: (row.querySelector(".pill")?.textContent ?? "").trim(),
        reasons: row.querySelectorAll('ul[aria-label="Reasons the file was rejected"] > li').length,
      };
    });
    if (!rejected) {
      throw new Finding(`The step says each demo tenant lists a rejected upload with identifiers, but none is listed in ${TENANT[ACCOUNT]}.`);
    }
    if (rejected.pill !== "Rejected") throw new Finding("The rejected upload is not marked Rejected.");
    if (rejected.reasons === 0) throw new Finding("The rejected upload does not list the reasons it was rejected.");
  },

  // Exporting and building are not done here: the walk only checks that the controls are offered.
  export: async (page) => {
    await onDatasets(page);
    await require(
      page,
      "The Datasets section lists no accepted dataset with an export control.",
      () =>
        Array.from(document.querySelectorAll('[data-testid="dataset-accepted"] button')).some((button) =>
          /^Export CSV of .+$/.test(button.textContent.trim()),
        ),
      "",
    );
  },

  "live-build": async (page) => {
    await onDatasets(page);
    await require(
      page,
      "The Datasets section lists no accepted dataset with a Build profile button.",
      () =>
        Array.from(document.querySelectorAll('[data-testid="dataset-accepted"] button')).some(
          (button) => button.textContent.trim() === "Build profile",
        ),
      "",
    );
  },

  experiments: async (page) => {
    await require(
      page,
      "Take me there did not open the Try it page.",
      () =>
        window.location.pathname === "/samples" &&
        Array.from(document.querySelectorAll("h1")).some((h1) => h1.textContent.trim() === "Try it with sample files"),
      "",
    );
    await require(
      page,
      "Try it does not say the planted-trait file should show its trait with a lift near 3.",
      () => {
        const text = document.querySelector('[data-testid="sample-planted-trait"]')?.textContent ?? "";
        return text.includes("Expected result") && /lift (close to|near|of about|of) ×?3(\.0)?\b/.test(text);
      },
      "",
    );
    await require(
      page,
      "Try it does not say the shuffled-history file should fail its holdout test.",
      () => /fails? its holdout/.test(document.querySelector('[data-testid="sample-shuffled-history"]')?.textContent ?? ""),
      "",
    );
    await ticksItself(page, "experiments");
  },

  "audit-chain": async (page) => {
    const opened = await until(
      page,
      () =>
        window.location.pathname === "/admin/audit" &&
        Array.from(document.querySelectorAll("h1")).some((h1) => h1.textContent.trim() === "Audit log"),
      "",
    );
    if (!opened) {
      if (!isAdmin(ACCOUNT)) throw new NotApplicable("The step is for admins.");
      throw new Finding("Take me there did not open the Audit log.");
    }
    // Verify chain only reads the log.
    await clickOn(page, { selector: "button", text: "Verify chain" }, "The Audit log shows no Verify chain button.");
    await require(
      page,
      "Verify chain gave no result.",
      () => document.querySelector('[data-testid="verify-result"]') !== null,
      "",
      30_000,
    );
    const result = await page.evaluate(() => {
      const node = document.querySelector('[data-testid="verify-result"]');
      return { valid: node?.getAttribute("data-valid"), text: (node?.textContent ?? "").trim() };
    });
    if (result.valid !== "true") throw new Finding(`The audit chain did not verify: the page says “${result.text}”.`);
    await ticksItself(page, "audit-chain");
  },

  "other-tenant": async (page, control) => {
    await require(
      page,
      "Take me there did not open a profile, so there is no address to copy.",
      (pattern) => new RegExp(pattern).test(window.location.pathname),
      PROFILE_PATH.source,
    );
    const address = (await shown(page)).path;
    await page.mouse.move(400, 450);
    await page.mouse.wheel(0, -100_000);
    await pause(page, 500);
    await clickOn(page, { selector: "button", text: "Sign out" }, "The top bar shows no Sign out button.");
    await require(
      page,
      "Sign out did not return to the signed-out home page.",
      () => Array.from(document.querySelectorAll("button")).some((button) => button.textContent.trim() === "Sign in"),
      "",
      15_000,
    );
    walk!.appLoaded = false;
    await signInByMouse(page, OTHER_TENANT);
    await require(
      page,
      `After signing in as ${OTHER_TENANT} the top bar does not name ${TENANT[OTHER_TENANT]}.`,
      (name) => document.querySelector('[data-testid="tenant-name"]')?.textContent.trim() === name,
      TENANT[OTHER_TENANT],
    );

    // The other tenant is meant to be refused: that 404 is the expected answer.
    control.allowResponse(404, PROFILE_API_PATH);
    control.allowConsole(/status of 404/);
    const answer = page.waitForResponse(
      (response) => response.url().includes("/api/") && new URL(response.url()).pathname.endsWith(address),
      { timeout: 20_000 },
    );
    await page.goto(address);
    const response = await answer.catch(() => null);
    if (!response) throw new Finding("Opening the copied address made no request for the profile.");
    if (response.status() !== 404) {
      throw new Finding(`The other tenant's user asked for the copied address and got status ${String(response.status())}, not “not found”.`);
    }
    await require(
      page,
      "The page does not tell the other tenant's user that the profile could not be loaded.",
      () => Array.from(document.querySelectorAll('[role="alert"]')).some((alert) => alert.textContent.includes("could not be loaded")),
      "",
    );
  },
};

/** Where each step's link leads: the address and, where it is fixed, the visible heading. */
const LANDS: Record<string, { where: string; path: RegExp; h1: string | null }> = {
  "signed-in": { where: "the Profiles page", path: /^\/profiles$/, h1: "Profiles and datasets" },
  summary: { where: "a profile", path: PROFILE_PATH, h1: null },
  "build-record": { where: "a profile", path: PROFILE_PATH, h1: null },
  "privacy-gate": { where: "the Profiles page", path: /^\/profiles$/, h1: "Profiles and datasets" },
  export: { where: "the Profiles page", path: /^\/profiles$/, h1: "Profiles and datasets" },
  "live-build": { where: "the Profiles page", path: /^\/profiles$/, h1: "Profiles and datasets" },
  experiments: { where: "the Try it page", path: /^\/samples$/, h1: "Try it with sample files" },
  "audit-chain": { where: "the Audit log", path: /^\/admin\/audit$/, h1: "Audit log" },
};

async function landedOn(page: Page, id: string): Promise<void> {
  const lands = LANDS[id];
  if (!lands) return;
  const at = await shown(page);
  if (!lands.path.test(at.path)) throw new Finding(`Take me there did not stay on ${lands.where}.`);
  if (lands.h1 === null ? at.h1 === "" : at.h1 !== lands.h1) {
    throw new Finding(`${lands.where[0]?.toUpperCase() ?? ""}${lands.where.slice(1)} does not show its heading.`);
  }
}

test.beforeAll(({ browserName }) => {
  walk = new Walk("browsers", browserName);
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

test(`${ACCOUNT} follows the demo guide`, async ({ page, context }) => {
  test.setTimeout(240_000);
  const recorder = walk!;
  recorder.watch(context, page);
  try {
    await signIn(recorder, page, ACCOUNT);
  } catch (error) {
    recorder.plan(Array.from({ length: FALLBACK_STEP_COUNT }, (_, index) => ({ id: `guide-${String(index + 1)}`, account: ACCOUNT })));
    await recorder.recordMissing(`The walk could not start: ${error instanceof Error ? error.message : String(error)}`);
    return;
  }
  await pause(page, 500);

  // The panel lists the steps for the account's role once the account has loaded, as the top bar shows.
  await until(page, () => document.querySelector('[data-testid="tenant-name"]') !== null, "");
  await until(page, () => document.querySelectorAll("ol.guide__steps > li").length > 0, "");
  const ids = await page.evaluate(() =>
    Array.from(document.querySelectorAll("ol.guide__steps > li")).map((item) =>
      (item.getAttribute("data-testid") ?? "").replace(/^guide-step-/, ""),
    ),
  );
  const planned = ids.length > 0 ? ids.length : FALLBACK_STEP_COUNT;
  recorder.plan(Array.from({ length: planned }, (_, index) => ({ id: `guide-${String(index + 1)}`, account: ACCOUNT })));
  if (ids.length === 0) {
    await recorder.recordMissing(`The demo guide panel did not show its steps to ${ACCOUNT}.`);
    return;
  }

  for (const [index, id] of ids.entries()) {
    await recorder.step(
      `guide-${String(index + 1)}`,
      ACCOUNT,
      async (control) => {
        await clickOn(
          page,
          { selector: `${stepItem(id)} a.guide-step__go` },
          "The step is no longer shown in the guide panel.",
        );
        await pause(page, 500);
        const follow = FOLLOW[id];
        if (!follow) {
          const title = await page.evaluate(
            (selector) => (document.querySelector(`${selector} .guide-step__title`)?.textContent ?? "").trim(),
            stepItem(id),
          );
          throw new Finding(`The walk has no reading of the step “${title}”; it was not followed.`);
        }
        await follow(page, control);
        await landedOn(page, id);
      },
      { axe: RUN_AXE },
    );
  }
});
