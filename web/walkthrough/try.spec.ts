import { existsSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Browser, type BrowserContext, type Page, type TestInfo } from "@playwright/test";
import type { DemoUser } from "../e2e/helpers";
import {
  buildFromRow,
  datasetRow,
  downloadSample,
  exportDataset,
  mainNav,
  PROFILE_API_PATH,
  PROFILE_PATH,
  readProfile,
  signIn,
  TENANT,
  uploadCsv,
} from "./app";
import {
  Finding,
  holds,
  MAY_MUTATE,
  must,
  NO_MUTATION,
  NotApplicable,
  STRICT,
  Walk,
  type Displayed,
  type StepControl,
} from "./recorder";

// Every numbered item under "Things to try" in README.md, as the account it names, the way a
// first-time client would do it. What does not work is recorded, not fixed.

const PLANTED_TRAIT = "Placed most orders through the kiosk channel";
const WORKSPACE_SLUG = "harbor";
const AUDIT_ACTIONS = ["dataset.exported", "workspace.reset", "workspace.restored"] as const;
const SAMPLES_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "samples");

/** The account each README item names; an item that names none continues as the one before. */
const ITEMS: readonly { id: string; account: DemoUser }[] = [
  { id: "try-1", account: "orchard-analyst" },
  { id: "try-2", account: "orchard-analyst" },
  { id: "try-3", account: "harbor-admin" },
  { id: "try-4", account: "harbor-admin" },
  // "Sign in as a user of the other tenant": Orchard, whose admin item 6 uses next.
  { id: "try-5", account: "orchard-admin" },
  { id: "try-6", account: "orchard-admin" },
  { id: "try-7", account: "harbor-admin" },
];

interface Session {
  account: DemoUser;
  context: BrowserContext;
  page: Page;
}

let walk: Walk | null = null;
let session: Session | null = null;
/** What item 3 saw in Harbor, so item 5 can look for it from the other tenant. */
const harborSeen: { profilePath: string | null; datasets: string[] } = { profilePath: null, datasets: [] };

/** A fresh browser, signed in as `account` (a new visitor's browser per account). */
async function as(browser: Browser, testInfo: TestInfo, account: DemoUser): Promise<Page> {
  if (session?.account === account && !session.page.isClosed()) return session.page;
  await session?.context.close();
  session = null;
  const { baseURL, viewport, colorScheme } = testInfo.project.use;
  const context = await browser.newContext({
    ...(baseURL ? { baseURL } : {}),
    ...(viewport ? { viewport } : {}),
    ...(colorScheme ? { colorScheme } : {}),
    acceptDownloads: true,
  });
  const page = await context.newPage();
  walk!.watch(context, page);
  session = { account, context, page };
  await signIn(walk!, page, account);
  return page;
}

async function openProfiles(page: Page): Promise<void> {
  await mainNav(page).getByRole("link", { name: "Profiles" }).click();
  await must("The Profiles page did not open.", () =>
    expect(page.getByRole("heading", { level: 1, name: "Profiles and datasets" })).toBeVisible(),
  );
}

/** Opens the profile row marked with this status; null when there is none. */
async function openProfileMarked(page: Page, status: string): Promise<boolean> {
  await openProfiles(page);
  const rows = page.locator("table.profiles tbody tr");
  await must("The Profiles page lists no profiles.", () => expect(rows.first()).toBeVisible());
  const row = rows.filter({ has: page.locator(".pill", { hasText: status }) }).first();
  if (!(await row.isVisible())) return false;
  await row.getByRole("link").click();
  await must("The profile did not open.", () => expect(page).toHaveURL((url) => PROFILE_PATH.test(url.pathname)));
  return true;
}

async function verifyChain(page: Page): Promise<void> {
  await mainNav(page).getByRole("link", { name: "Audit log" }).click();
  await must("The Audit log did not open.", () =>
    expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible(),
  );
  await page.getByRole("button", { name: "Verify chain" }).click();
  const result = page.getByTestId("verify-result");
  await must("Verify chain gave no result.", () => expect(result).toBeVisible({ timeout: 30_000 }));
  if ((await result.getAttribute("data-valid")) !== "true") {
    throw new Finding(`The audit chain did not verify: the page says “${(await result.innerText()).trim()}”.`);
  }
}

/** Reads the profile on screen and records it; returns the number of its displayed file. */
async function recordProfile(page: Page, account: DemoUser): Promise<{ n: number; dataset: string; file: string }> {
  const displayed = await readProfile(page, account);
  const n = walk!.nextNumber(account);
  return { n, dataset: displayed.dataset, file: walk!.writeDisplayed(account, n, displayed) };
}

/** An admin exports the dataset behind a recorded profile and names the CSV in its displayed file. */
async function exportBehind(page: Page, account: DemoUser, recorded: { n: number; dataset: string }): Promise<void> {
  await openProfiles(page);
  const row = datasetRow(page, recorded.dataset);
  const file = `export-${account}-${String(recorded.n)}.csv`;
  await exportDataset(walk!, page, row, recorded.dataset, file);
  const path = join(walk!.dir, `displayed-${account}-${String(recorded.n)}.json`);
  const displayed = JSON.parse(await readFile(path, "utf8")) as Displayed;
  displayed.export = file;
  walk!.writeDisplayed(account, recorded.n, displayed);
}

/** A sample file as the README names it, from the repository when present, else from Try it. */
async function sampleFile(page: Page, sample: string): Promise<Buffer> {
  const local = join(SAMPLES_DIR, `${sample}.csv`);
  if (existsSync(local)) return readFile(local);
  await mainNav(page).getByRole("link", { name: "Try it" }).click();
  return downloadSample(page, sample);
}

/** Item 6, for one experiment file: upload, build live, open the profile, export its dataset. */
async function experiment(page: Page, control: StepControl, sample: "planted-trait" | "shuffled-history"): Promise<void> {
  const account: DemoUser = "orchard-admin";
  await mainNav(page).getByRole("link", { name: "Try it" }).click();
  const csv = await downloadSample(page, sample);
  const hint = page.getByTestId("samples-upload-hint").getByRole("link", { name: "Profiles" });
  await must("Try it does not point an admin to the upload form on Profiles.", () => hint.click());
  const name = `${sample} walkthrough ${String(Date.now())}`;
  const result = await uploadCsv(page, `${sample}.csv`, csv, name);
  if (!result.includes("was accepted")) throw new Finding(`Uploading ${sample}.csv was not accepted: “${result}”.`);

  const row = page.locator("table.datasets tbody tr").filter({ hasText: name }).first();
  await buildFromRow(row, name);
  await row.getByRole("region", { name: "Live build" }).getByRole("link", { name: "Open the profile" }).click();
  await must("The new profile did not open.", () => expect(page).toHaveURL((url) => PROFILE_PATH.test(url.pathname)));
  const recorded = await recordProfile(page, account);
  await must(`The profile built from ${sample}.csv shows no stored build timeline.`, () =>
    expect(page.locator("#build-timeline-heading")).toBeVisible(),
  );

  if (sample === "planted-trait") {
    const trait = page.locator("table.traits tbody tr").filter({ hasText: PLANTED_TRAIT });
    if (!(await holds(() => expect(trait).toBeVisible()))) {
      control.note(`The profile built from planted-trait.csv does not list the trait “${PLANTED_TRAIT}”.`);
    } else {
      const lift = (await trait.locator(".lift__value").innerText()).trim();
      const value = Number(lift.replace(/[^\d.]/g, ""));
      if (!(Math.abs(value - 3) <= 0.1)) {
        control.note(`The kiosk trait shows a lift of ${lift}, not about 3.0 as the README says.`);
      }
    }
  } else {
    const verdict = (await page.locator(".gate__verdict .verdict").innerText()).trim();
    if (verdict !== "Failed") control.note(`The profile built from shuffled-history.csv shows its holdout test as “${verdict}”, not failed.`);
  }
  await exportBehind(page, account, recorded);
}

/** Looks through the audit pages, newest first, for each action. */
async function auditLists(page: Page, actions: readonly string[]): Promise<string[]> {
  const missing = new Set(actions);
  const table = page.locator("table.audit tbody");
  const next = page.getByRole("navigation", { name: "Audit pages" }).getByRole("button", { name: "Next" });
  for (let pageNumber = 0; pageNumber < 10 && missing.size > 0; pageNumber += 1) {
    await must("The audit log lists no entries.", () => expect(table.locator("tr").first()).toBeVisible());
    const actionsShown = await table.locator("td code").allInnerTexts();
    for (const action of actionsShown) missing.delete(action.trim());
    if (missing.size === 0 || !(await next.isVisible()) || !(await next.isEnabled())) break;
    const before = await table.locator("tr").first().innerText();
    await next.click();
    await expect(table.locator("tr").first()).not.toHaveText(before);
  }
  return [...missing];
}

const FOLLOW: Record<string, (page: Page, control: StepControl) => Promise<void>> = {
  // 1. As orchard-analyst, open the published profile, follow a citation, open Validation.
  "try-1": async (page) => {
    if (!(await openProfileMarked(page, "Published"))) throw new Finding("Orchard has no published profile to open.");
    await recordProfile(page, "orchard-analyst");
    await page.locator("section.summary .claim button.cite").first().click();
    await must("Choosing a citation in the summary did not jump to its evidence record.", async () => {
      const active = page.locator("li.evidence[data-active]");
      await expect(active).toBeFocused();
      await expect(active).toBeInViewport();
    });
    const details = page.locator("section.summary details.checks");
    await details.locator("summary").click();
    await must("Opening “Validation” does not show four checks.", async () => {
      await expect(details).toHaveAttribute("open", "");
      await expect(details.locator("tbody tr")).toHaveCount(4);
    });
  },

  // 2. Customers, filtered to Promising, and one customer's fit score and evidence.
  "try-2": async (page) => {
    await mainNav(page).getByRole("link", { name: "Customers" }).click();
    await must("The Customers page did not open.", () =>
      expect(page.getByRole("heading", { level: 1, name: "Customers" })).toBeVisible(),
    );
    const promising = page.getByRole("radio", { name: "Promising" });
    await promising.click();
    await must("Choosing Promising did not select it.", () => expect(promising).toBeChecked());
    await must("Filtering to Promising did not change the list.", () => expect(page).toHaveURL(/segment=promising/));
    const first = page.locator("table.customers tbody tr").first();
    await must("No customer is listed as Promising.", () => expect(first).toBeVisible());
    await must("The first customer listed under Promising is not tagged Promising.", () =>
      expect(first.locator('.tag[data-segment="promising"]')).toBeVisible(),
    );
    const ref = (await first.locator("a.ref").innerText()).trim();
    await first.locator("a.ref").click();
    await must(`The page of customer ${ref} did not open.`, () =>
      expect(page.getByRole("heading", { level: 1, name: ref })).toBeVisible(),
    );
    await must("The customer page shows no fit score.", () => expect(page.getByTestId("insight-score")).toHaveText(/^\d{1,3}$/));
    await must("The customer page shows no cited evidence.", () =>
      expect(page.locator("section.insight li.evidence").first()).toBeVisible(),
    );
  },

  // 3. As harbor-admin, publish the validated profile; see the rejected upload; upload contains-identifiers.csv.
  "try-3": async (page, control) => {
    const account: DemoUser = "harbor-admin";
    const opened = await openProfileMarked(page, "Validated");
    if (!opened) {
      control.note("Harbor lists no validated profile to publish.");
      if (!(await openProfileMarked(page, "Published"))) throw new Finding("Harbor has no profile to open.");
    }
    harborSeen.profilePath = new URL(page.url()).pathname;
    await must("The profile does not say its promising customers come from the rule.", () =>
      expect(page.locator("main")).toContainText(/rule/i),
    );
    if (opened) {
      if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
      await page.getByRole("button", { name: "Publish", exact: true }).click();
      await page.getByRole("button", { name: "Confirm publish" }).click();
      await must("After Confirm publish the profile is not marked Published.", () =>
        expect(page.locator(".profile-head .pill")).toHaveText("Published"),
      );
    }
    const recorded = await recordProfile(page, account);
    await exportBehind(page, account, recorded);

    harborSeen.datasets = (await page.locator("table.datasets .cell-title").allInnerTexts()).map((name) => name.trim());
    const rejected = page.getByTestId("dataset-rejected");
    await must("No rejected upload is listed with its gate report.", () =>
      expect(rejected.first().getByRole("list", { name: "Reasons the file was rejected" })).toBeVisible(),
    );
    const before = await rejected.count();
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
    const csv = await sampleFile(page, "contains-identifiers");
    if (!page.url().endsWith("/profiles")) await openProfiles(page);
    const name = `contains-identifiers walkthrough ${String(Date.now())}`;
    const result = await uploadCsv(page, "contains-identifiers.csv", csv, name);
    if (!result.includes("was rejected")) throw new Finding(`The privacy gate did not reject contains-identifiers.csv: “${result}”.`);
    await must("The new rejected upload is not added to the datasets list.", () => expect(rejected).toHaveCount(before + 1));
  },

  // 4. The audit log verifies.
  "try-4": async (page) => {
    await verifyChain(page);
  },

  // 5. A user of the other tenant sees none of Harbor's data.
  "try-5": async (page, control) => {
    await must("The top bar does not name Orchard Demo Retail.", () =>
      expect(page.getByTestId("tenant-name")).toHaveText(TENANT["orchard-admin"]),
    );
    await expect(page.locator("table.datasets tbody tr").first()).toBeVisible();
    const shown = (await page.locator("table.datasets .cell-title").allInnerTexts()).map((name) => name.trim());
    const leaked = harborSeen.datasets.filter((name) => /harbor/i.test(name) && shown.includes(name));
    if (leaked.length > 0) control.note(`Orchard's Profiles page lists Harbor's datasets: ${leaked.join(", ")}.`);
    if (harborSeen.profilePath) {
      control.allowResponse(404, PROFILE_API_PATH);
      control.allowConsole(/status of 404/);
      const path = harborSeen.profilePath;
      const answer = page.waitForResponse(
        (response) => response.url().includes("/api/") && new URL(response.url()).pathname.endsWith(path),
        { timeout: 20_000 },
      );
      await page.goto(path);
      const response = await must("Opening Harbor's profile address made no request.", () => answer);
      if (response.status() !== 404) {
        throw new Finding(`Orchard's user opened Harbor's profile address and got status ${String(response.status())}.`);
      }
      await must("The page does not say the profile could not be loaded.", () =>
        expect(page.getByRole("alert")).toContainText("could not be loaded"),
      );
    }
  },

  // 6. As orchard-admin: planted-trait.csv (and shuffled-history.csv) uploaded and built live.
  "try-6": async (page, control) => {
    if (!MAY_MUTATE) {
      await mainNav(page).getByRole("link", { name: "Try it" }).click();
      await downloadSample(page, "planted-trait");
      throw new NotApplicable(NO_MUTATION);
    }
    await experiment(page, control, "planted-trait");
    await experiment(page, control, "shuffled-history");
  },

  // 7. As harbor-admin: export, reset, restore; the audit log still verifies and lists all three.
  "try-7": async (page) => {
    const account: DemoUser = "harbor-admin";
    await openProfiles(page);
    const row = page.getByTestId("dataset-accepted").first();
    await must("Harbor lists no accepted dataset to export.", () => expect(row).toBeVisible());
    const name = (await row.locator(".cell-title").innerText()).trim();
    await exportDataset(walk!, page, row, name, `export-${account}-${String(walk!.nextNumber(account))}.csv`);
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);

    await mainNav(page).getByRole("link", { name: "Workspace" }).click();
    await must("The Workspace page did not open.", () =>
      expect(page.getByRole("heading", { level: 1, name: "Workspace" })).toBeVisible(),
    );
    await page.getByLabel(`Type ${WORKSPACE_SLUG} to confirm`).fill(WORKSPACE_SLUG);
    await page.getByRole("button", { name: "Reset workspace" }).click();
    const outcome = page.getByTestId("workspace-outcome");
    await must("Reset did not report that the workspace was reset.", () =>
      expect(outcome).toContainText("Workspace reset", { timeout: 60_000 }),
    );
    await page.getByRole("button", { name: "Restore demo data" }).click();
    await must("Restore did not report that the demo data was restored within two minutes.", () =>
      expect(outcome).toContainText("Demo data restored", { timeout: 120_000 }),
    );
    await verifyChain(page);
    const missing = await auditLists(page, AUDIT_ACTIONS);
    if (missing.length > 0) throw new Finding(`The audit log does not list ${missing.join(", ")}.`);
  },
};

test.beforeAll(({ browserName }) => {
  walk = new Walk("try", browserName);
  walk.plan(ITEMS.map((item) => ({ ...item })));
});

test.afterAll(async () => {
  await walk?.recordMissing("The walk did not reach this item: it stopped or ran out of time at an earlier one.");
  await session?.context.close();
  session = null;
  if (STRICT && walk) {
    const problems = walk.strictProblems();
    expect(problems, problems.join("\n")).toEqual([]);
  }
});

test("a first-time client works through Things to try", async ({ browser }, testInfo) => {
  test.setTimeout(330_000);
  for (const { id, account } of ITEMS) {
    await walk!.step(id, account, async (control) => {
      const page = await as(browser, testInfo, account);
      const follow = FOLLOW[id];
      if (!follow) throw new Finding(`The walk has no reading of ${id}.`);
      await follow(page, control);
    });
  }
});
