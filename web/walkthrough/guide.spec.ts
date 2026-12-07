import { expect, test, type Locator, type Page } from "@playwright/test";
import type { DemoUser } from "../e2e/helpers";
import {
  buildFromRow,
  datasetRow,
  exportDataset,
  isAdmin,
  PROFILE_API_PATH,
  PROFILE_PATH,
  readProfile,
  signIn,
  statusTheStepNames,
  TENANT,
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

// A first-time visitor follows the demo guide, as each demo account, in the order the panel
// prints its steps and through each step's own "Take me there" link, doing only what the
// step's text says. What does not work for that account is recorded, not fixed.
// The browsers part runs this same walk as orchard-admin only in WebKit (browsers-webkit), and
// firefox.spec.ts in Firefox, recording into $WALK_OUT/browsers/ with the browser in each file name.

const ACCOUNTS: readonly DemoUser[] = ["orchard-analyst", "orchard-admin", "harbor-analyst", "harbor-admin"];
/** The user of the other tenant with the same role, for the step that says to switch tenant. */
const OTHER_TENANT: Record<DemoUser, DemoUser> = {
  "orchard-analyst": "harbor-analyst",
  "orchard-admin": "harbor-admin",
  "harbor-analyst": "orchard-analyst",
  "harbor-admin": "orchard-admin",
};
/** The account the browsers part walks as. */
const BROWSERS_ACCOUNT: DemoUser = "orchard-admin";
/** How many steps the guide shows each role (admins 9, analysts 7 without the two admin steps); used only if the panel cannot be read. */
const fallbackStepCount = (account: DemoUser): number => (isAdmin(account) ? 9 : 7);
/** The steps only admins can do; the guide does not list them for analysts. */
const ADMIN_STEPS: readonly string[] = ["export", "audit-chain"];

interface GuideState {
  account: DemoUser;
  page: Page;
  item: Locator;
  control: StepControl;
  profilePath: string | null;
  dataset: string | null;
  displayed: { n: number; data: Displayed } | null;
}

let walk: Walk | null = null;

function panel(page: Page): Locator {
  return page.getByRole("complementary", { name: "Demo guide" });
}

async function ticksItself(state: GuideState): Promise<void> {
  await must("The step says it ticks itself, but its Mark as done box stayed empty.", () =>
    expect(state.item.getByRole("checkbox")).toBeChecked(),
  );
}

async function tickByHand(state: GuideState): Promise<void> {
  await state.item.getByRole("checkbox").check();
  await must("Ticking the step's Mark as done box did not mark it done.", () =>
    expect(state.item.locator(".guide-step__state")).toHaveText("Status: Done"),
  );
}

async function onDatasets(page: Page): Promise<void> {
  await must("Take me there did not open the Datasets section of the Profiles page.", async () => {
    await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
    await expect(page.locator("#datasets-heading")).toBeVisible();
  });
}

/** The dataset behind the profile seen earlier in the walk, else the first accepted one. */
async function theDataset(state: GuideState): Promise<{ row: Locator; name: string }> {
  const { page, dataset } = state;
  if (dataset !== null && (await holds(() => expect(datasetRow(page, dataset)).toBeVisible()))) {
    return { row: datasetRow(page, dataset), name: dataset };
  }
  const row = page.getByTestId("dataset-accepted").first();
  await must("The Datasets section lists no accepted dataset.", () => expect(row).toBeVisible());
  return { row, name: (await row.locator(".cell-title").innerText()).trim() };
}

/** What a reader does for each step, keyed by the step's id in the panel. */
const FOLLOW: Record<string, (state: GuideState) => Promise<void>> = {
  "signed-in": async (state) => {
    const { page, account } = state;
    await must("Take me there did not open the Profiles page.", () => expect(page).toHaveURL(/\/profiles$/));
    await must(`The top bar does not name the tenant “${TENANT[account]}”.`, () =>
      expect(page.getByTestId("tenant-name")).toHaveText(TENANT[account]),
    );
    const role = isAdmin(account) ? "Admin" : "Analyst";
    await must(`The top bar does not show the account with the role “${role}”.`, () =>
      expect(page.locator(".session__role")).toHaveText(role),
    );
    const listed = await panel(page)
      .getByRole("list", { name: "Demo guide steps" })
      .getByRole("listitem")
      .evaluateAll((items) => items.map((item) => (item.getAttribute("data-testid") ?? "").replace(/^guide-step-/, "")));
    await must(`The guide does not count its progress out of the ${String(listed.length)} steps it shows.`, () =>
      expect(panel(page).locator(".guide__progress")).toHaveText(new RegExp(`^\\d+ of ${String(listed.length)} steps done$`)),
    );
    const offered = ADMIN_STEPS.filter((id) => listed.includes(id));
    if (isAdmin(account)) {
      if (offered.length !== ADMIN_STEPS.length) throw new Finding("The guide does not show an admin the admin steps.");
    } else {
      if (offered.length > 0) throw new Finding(`The guide shows an analyst steps only admins can do: ${offered.join(", ")}.`);
      await must("The guide does not tell an analyst that admins see more steps.", () =>
        expect(panel(page).getByTestId("guide-role-note")).toContainText("Admins see 2 more steps"),
      );
    }
    await ticksItself(state);
  },

  summary: async (state) => {
    const { page, account, control, item } = state;
    const said = statusTheStepNames((await item.locator(".guide-step__what").innerText()).trim());
    await must("Take me there did not open a profile: the tenant seems to have none.", () =>
      expect(page).toHaveURL((url) => PROFILE_PATH.test(url.pathname)),
    );
    state.profilePath = new URL(page.url()).pathname;
    const displayed = await readProfile(page, account);
    const n = walk!.nextNumber(account);
    state.displayed = { n, data: displayed };
    state.dataset = displayed.dataset;
    walk!.writeDisplayed(account, n, displayed);
    await ticksItself(state);

    if (said === null) {
      control.note("The step does not say which profile its link opens.");
    } else if (displayed.status !== said) {
      control.note(`The step says it opens the profile marked “${said}”, but the profile it opens is marked “${displayed.status}”.`);
    }
    if (displayed.summary.sentences.length === 0) throw new Finding("The written summary has no sentences to read.");
    const uncited = displayed.summary.sentences.filter((sentence) => sentence.evidence.length === 0);
    if (uncited.length > 0) {
      control.note(`${String(uncited.length)} summary sentences cite no evidence, though the step says every sentence does.`);
    }
    const cite = page.locator("section.summary .claim button.cite").first();
    await cite.click();
    await must("Choosing a citation did not highlight the evidence record it points to.", () =>
      expect(page.locator("li.evidence[data-active]")).toBeFocused(),
    );
  },

  "build-record": async (state) => {
    const { page } = state;
    await must("Take me there did not lead to the build record at the foot of the profile.", async () => {
      await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]{36}#build-timeline-heading$/);
      await expect(page.locator("#build-timeline-heading")).toBeInViewport();
    });
    const sentences = page.getByRole("list", { name: "Summary sentences and their checks" }).locator("li.build-sentence");
    await must("The build record lists no summary sentences.", () => expect(sentences.first()).toBeVisible());
    const count = await sentences.count();
    for (let index = 0; index < count; index += 1) {
      const sentence = sentences.nth(index);
      const label = `Checks for sentence ${String(index + 1)}`;
      await must(`Sentence ${String(index + 1)} of the build record does not show four checks.`, () =>
        expect(sentence.getByRole("list", { name: label }).getByRole("listitem")).toHaveCount(4),
      );
      await must(`Sentence ${String(index + 1)} of the build record shows no decision score line.`, () =>
        expect(sentence).toContainText("Decision score"),
      );
    }
    await tickByHand(state);
  },

  "privacy-gate": async (state) => {
    const { page, account } = state;
    await onDatasets(page);
    const rejected = page.getByTestId("dataset-rejected").first();
    if (!(await holds(() => expect(rejected).toBeVisible()))) {
      throw new Finding(`The step says each demo tenant lists a rejected upload with identifiers, but none is listed in ${TENANT[account]}.`);
    }
    await must("The rejected upload is not marked Rejected.", () => expect(rejected.locator(".pill")).toHaveText("Rejected"));
    await must("The rejected upload does not list the reasons it was rejected.", () =>
      expect(
        rejected.getByRole("list", { name: "Reasons the file was rejected" }).getByRole("listitem").first(),
      ).toBeVisible(),
    );
    await tickByHand(state);
  },

  export: async (state) => {
    const { page, account } = state;
    await onDatasets(page);
    const controls = page.getByRole("button", { name: /^Export CSV of .+$/ });
    if (!isAdmin(account)) {
      await expect(page.getByTestId("dataset-accepted").first()).toBeVisible();
      if ((await controls.count()) > 0) {
        throw new Finding("The step is for admins, yet an analyst is offered the export control.");
      }
      throw new NotApplicable("The step is for admins; an analyst sees no export control, as the step implies.");
    }
    const { row, name } = await theDataset(state);
    const n = state.displayed?.n ?? walk!.nextNumber(account);
    const file = `export-${walk!.fileTag}${account}-${String(n)}.csv`;
    await exportDataset(walk!, page, row, name, file);
    const shown = state.displayed;
    if (shown?.data.dataset === name) {
      shown.data.export = file;
      walk!.writeDisplayed(account, shown.n, shown.data);
    }
    await tickByHand(state);
  },

  "live-build": async (state) => {
    const { page } = state;
    await onDatasets(page);
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
    const { row, name } = await theDataset(state);
    const href = await buildFromRow(row, name);
    if (!PROFILE_PATH.test(href)) throw new Finding("The Live build region did not link to the new profile.");
    await tickByHand(state);
  },

  experiments: async (state) => {
    const { page } = state;
    await must("Take me there did not open the Try it page.", () =>
      expect(page.getByRole("heading", { level: 1, name: "Try it with sample files" })).toBeVisible(),
    );
    await must("Try it does not say the planted-trait file should show its trait with a lift near 3.", async () => {
      const planted = page.getByTestId("sample-planted-trait");
      await expect(planted).toContainText("Expected result");
      await expect(planted).toContainText(/lift (close to|near|of about|of) ×?3(\.0)?\b/);
    });
    await must("Try it does not say the shuffled-history file should fail its holdout test.", () =>
      expect(page.getByTestId("sample-shuffled-history")).toContainText(/fails? its holdout/),
    );
    await ticksItself(state);
  },

  "audit-chain": async (state) => {
    const { page, account } = state;
    if (!isAdmin(account)) {
      const refused = page.getByRole("heading", { level: 1, name: "This page is for admins" });
      if (await holds(() => expect(refused).toBeVisible())) {
        throw new NotApplicable("The step is for admins; an analyst who follows the link is told the page is for admins.");
      }
      throw new Finding("The step is for admins, yet the link did not tell an analyst that the page is for admins.");
    }
    await must("Take me there did not open the Audit log.", () =>
      expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible(),
    );
    await page.getByRole("button", { name: "Verify chain" }).click();
    const result = page.getByTestId("verify-result");
    await must("Verify chain gave no result.", () => expect(result).toBeVisible({ timeout: 30_000 }));
    if ((await result.getAttribute("data-valid")) !== "true") {
      throw new Finding(`The audit chain did not verify: the page says “${(await result.innerText()).trim()}”.`);
    }
    await ticksItself(state);
  },

  "other-tenant": async (state) => {
    const { page, account, control } = state;
    await must("Take me there did not open a profile, so there is no address to copy.", () =>
      expect(page).toHaveURL((url) => PROFILE_PATH.test(url.pathname)),
    );
    const address = new URL(page.url()).pathname;
    await tickByHand(state);

    await page.getByRole("button", { name: "Sign out" }).click();
    await must("Sign out did not return to the signed-out home page.", () =>
      expect(page.getByRole("button", { name: "Sign in" })).toBeVisible(),
    );
    walk!.appLoaded = false;
    const other = OTHER_TENANT[account];
    await signIn(walk!, page, other);
    await must(`After signing in as ${other} the top bar does not name ${TENANT[other]}.`, () =>
      expect(page.getByTestId("tenant-name")).toHaveText(TENANT[other]),
    );

    // The other tenant is meant to be refused: that 404 is the expected answer.
    control.allowResponse(404, PROFILE_API_PATH);
    control.allowConsole(/status of 404/);
    const answer = page.waitForResponse(
      (response) => response.url().includes("/api/") && new URL(response.url()).pathname.endsWith(address),
      { timeout: 20_000 },
    );
    await page.goto(address);
    const response = await must("Opening the copied address made no request for the profile.", () => answer);
    if (response.status() !== 404) {
      throw new Finding(`The other tenant's user asked for the copied address and got status ${String(response.status())}, not “not found”.`);
    }
    await must("The page does not tell the other tenant's user that the profile could not be loaded.", () =>
      expect(page.getByRole("alert")).toContainText("could not be loaded"),
    );
  },
};

const isBrowsersPart = (projectName: string): boolean => projectName.startsWith("browsers");

test.beforeAll(({ browserName }, testInfo) => {
  walk = new Walk(isBrowsersPart(testInfo.project.name) ? "browsers" : "guide", browserName);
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

for (const account of ACCOUNTS) {
  test(`${account} follows the demo guide`, async ({ page, context }, testInfo) => {
    test.skip(
      isBrowsersPart(testInfo.project.name) && account !== BROWSERS_ACCOUNT,
      `the browsers part walks the guide as ${BROWSERS_ACCOUNT} only`,
    );
    test.setTimeout(150_000);
    const recorder = walk!;
    recorder.watch(context, page);
    try {
      await signIn(recorder, page, account);
    } catch (error) {
      recorder.plan(Array.from({ length: fallbackStepCount(account) }, (_, index) => ({ id: `guide-${String(index + 1)}`, account })));
      await recorder.recordMissing(`The walk could not start: ${error instanceof Error ? error.message : String(error)}`);
      return;
    }

    // The panel lists the steps for the account's role once the account has loaded, as the top bar shows.
    await holds(() => expect(page.getByTestId("tenant-name")).toBeVisible());
    const list = panel(page).getByRole("list", { name: "Demo guide steps" });
    let ids: string[] = [];
    if (await holds(() => expect(list.getByRole("listitem").first()).toBeVisible())) {
      ids = await list
        .getByRole("listitem")
        .evaluateAll((items) => items.map((item) => (item.getAttribute("data-testid") ?? "").replace(/^guide-step-/, "")));
    }
    const planned = ids.length > 0 ? ids.length : fallbackStepCount(account);
    recorder.plan(Array.from({ length: planned }, (_, index) => ({ id: `guide-${String(index + 1)}`, account })));
    if (ids.length === 0) {
      await recorder.recordMissing(`The demo guide panel did not show its steps to ${account}.`);
      return;
    }

    const state: GuideState = {
      account,
      page,
      item: panel(page),
      control: {
        allowResponse: () => undefined,
        allowConsole: () => undefined,
        note: () => undefined,
        runAxe: () => Promise.resolve([]),
      },
      profilePath: null,
      dataset: null,
      displayed: null,
    };
    for (const [index, id] of ids.entries()) {
      await recorder.step(`guide-${String(index + 1)}`, account, async (control) => {
        const item = panel(page).getByTestId(`guide-step-${id}`);
        await must("The step is no longer shown in the guide panel.", () => expect(item).toBeVisible());
        await item.getByRole("link", { name: "Take me there" }).click();
        const follow = FOLLOW[id];
        if (!follow) {
          const title = (await item.locator(".guide-step__title").innerText()).trim();
          throw new Finding(`The walk has no reading of the step “${title}”; it was not followed.`);
        }
        state.item = item;
        state.control = control;
        await follow(state);
      });
    }
  });
}
