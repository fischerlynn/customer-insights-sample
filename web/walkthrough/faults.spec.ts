import { expect, test, type Browser, type BrowserContext, type Page, type Route } from "@playwright/test";
import { ISSUER_ORIGIN, openSignInPage, type DemoUser } from "../e2e/helpers";
import { chooseAccount, downloadSample, mainNav, PROFILE_API_PATH, signIn } from "./app";
import { isBlank, messageProblems, spinners } from "./checks";
import { Finding, holds, MAY_MUTATE, must, NO_MUTATION, NotApplicable, STRICT, Walk, type StepControl } from "./recorder";

// Failure cases: what a reader sees when something goes wrong. A finding is a blank page,
// raw error text, a loading indicator that never stops, or a message that does not tell the
// reader what to do next. Failures the local stack cannot produce on demand (the daily
// decision limit, an unreachable API) are made with Playwright routing, worded as the API words them.

const ACCOUNT: DemoUser = "orchard-admin";
/** The account whose password is typed wrongly; never the account the rest of this part uses. */
const LOCKOUT_ACCOUNT: DemoUser = "harbor-analyst";
const STEPS = [
  "fault-password",
  "fault-session",
  "fault-upload-notcsv",
  "fault-upload-empty",
  "fault-upload-column",
  "fault-build-interrupted",
  "fault-limit",
  "fault-unreachable",
  "fault-two-admins",
] as const;
const API = "**/api/**";

let walk: Walk | null = null;

test.beforeAll(({ browserName }) => {
  walk = new Walk("faults", browserName);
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

async function freshContext(browser: Browser): Promise<BrowserContext> {
  return browser.newContext({
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:8090",
    viewport: { width: 1440, height: 900 },
    colorScheme: "light",
    acceptDownloads: true,
  });
}

/** Blank page, a loading indicator still showing, and what each visible alert says. */
async function judgePage(page: Page, control: StepControl, where: string): Promise<void> {
  if (await isBlank(page)) control.note(`${where}, the page is blank.`);
  const loading = spinners(page);
  if ((await loading.count()) > 0 && (await loading.first().isVisible())) {
    control.note(`${where}, a loading indicator is still showing (“${(await loading.first().innerText()).trim()}”).`);
  }
  const alerts = page.getByRole("alert");
  for (let index = 0; index < Math.min(await alerts.count(), 3); index += 1) {
    const text = (await alerts.nth(index).innerText()).trim();
    if (text !== "") for (const problem of messageProblems(`${where}, the message`, text)) control.note(problem);
  }
}

/** Waits until loading has stopped, or up to `ms`; a loading indicator still showing is then a finding. */
async function settleLoading(page: Page, ms: number): Promise<void> {
  await holds(() => expect(spinners(page)).toHaveCount(0, { timeout: ms }));
}

interface UploadOutcome {
  kind: "accepted" | "rejected" | "error" | "none";
  text: string;
}

async function upload(page: Page, file: { name: string; mimeType: string; buffer: Buffer }, name: string): Promise<UploadOutcome> {
  if (!page.url().endsWith("/profiles")) await mainNav(page).getByRole("link", { name: "Profiles" }).click();
  const form = page.getByRole("form", { name: "Upload a dataset" });
  await must("The Profiles page shows no upload form.", () => expect(form).toBeVisible());
  await form.getByLabel("CSV file").setInputFiles(file);
  await form.getByLabel("Dataset name").fill(name);
  await form.getByRole("button", { name: "Upload" }).click();
  const result = page.locator(".upload__result").filter({ hasText: `“${name}”` });
  const failed = page.locator(".upload").getByRole("alert");
  const answered = await holds(() => expect(result.or(failed).first()).toBeVisible({ timeout: 30_000 }));
  if (!answered) {
    const button = (await form.getByRole("button").last().innerText()).trim();
    return { kind: "none", text: button };
  }
  if (await failed.first().isVisible()) return { kind: "error", text: (await failed.first().innerText()).trim() };
  const title = (await result.locator(".upload__result-title").innerText()).trim();
  const reasons = await result.locator(".gate-check__message").allInnerTexts();
  const text = [title, ...reasons.map((reason) => reason.replace(/\s+/g, " ").trim())].join(" ");
  return { kind: title.includes("was accepted") ? "accepted" : "rejected", text };
}

/** Uploads a file that should be refused and judges how the refusal reads. */
async function refusedUpload(
  page: Page,
  control: StepControl,
  file: { name: string; mimeType: string; buffer: Buffer },
  what: string,
): Promise<void> {
  if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
  control.allowResponse(400, /\/datasets$/);
  control.allowResponse(413, /\/datasets$/);
  control.allowResponse(415, /\/datasets$/);
  control.allowResponse(422, /\/datasets$/);
  control.allowConsole(/status of 4\d\d/);
  const outcome = await upload(page, file, `Walkthrough ${what}`);
  if (outcome.kind === "none") {
    throw new Finding(`After uploading ${what}, nothing answered within 30 seconds (the button reads “${outcome.text}”).`);
  }
  if (outcome.kind === "accepted") {
    throw new Finding(`${what[0]?.toUpperCase() ?? ""}${what.slice(1)} was accepted as a dataset: “${outcome.text}”.`);
  }
  for (const problem of messageProblems(`After uploading ${what}, the message`, outcome.text)) control.note(problem);
  if (await isBlank(page)) control.note(`After uploading ${what}, the page is blank.`);
}

/** The first accepted dataset row and its name. */
async function acceptedRow(page: Page) {
  const row = page.getByTestId("dataset-accepted").first();
  await must("The Datasets section lists no accepted dataset to build.", () => expect(row).toBeVisible({ timeout: 15_000 }));
  return { row, name: (await row.locator(".cell-title").innerText()).trim() };
}

/** The refusal the API sends when a build could need more decision-model calls than are left today. */
function limitRefusal(): { body: Record<string, unknown>; retryAfter: number; message: string } {
  const now = new Date();
  const midnight = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate() + 1);
  const [needed, limit, used] = [14, 200, 197];
  const message =
    `Daily decision-model limit reached: this build could need up to ${String(needed)} ` +
    `calls, but only ${String(limit - used)} of ${String(limit)} remain today ` +
    `(${String(used)} used). The allowance resets at 00:00 UTC.`;
  return {
    body: {
      type: "about:blank",
      title: "Too Many Requests",
      status: 429,
      detail: message,
      instance: "/api/v1/profiles",
      request_id: "walkthrough-limit",
    },
    retryAfter: Math.max(1, Math.ceil((midnight - now.getTime()) / 1000)),
    message,
  };
}

test("what a reader sees when things go wrong", async ({ page, context, browser }) => {
  test.setTimeout(330_000);
  const recorder = walk!;
  recorder.plan(STEPS.map((id) => ({ id, account: id === "fault-password" ? "none" : ACCOUNT })));

  /* ---------- A wrong password, then lockout (password mode only) ---------- */
  const signedOut = await freshContext(browser);
  const signInPage = await signedOut.newPage();
  recorder.watch(signedOut, signInPage);
  recorder.appLoaded = true;
  await recorder.step("fault-password", "none", async (control) => {
    await openSignInPage(signInPage);
    const password = signInPage.getByTestId("demo-password");
    if ((await password.count()) === 0) {
      throw new NotApplicable(
        "The sign-in service in this run is in open mode: it asks for no password, so there is no wrong password to type and no lockout to reach.",
      );
    }
    control.allowResponse(401, /\/authorize$/);
    control.allowResponse(429, /\/authorize$/);
    control.allowConsole(/status of (401|429)/);
    const error = signInPage.getByTestId("sign-in-error");
    const tryWrong = async () => {
      await signInPage.getByTestId(`demo-user-${LOCKOUT_ACCOUNT}`).check();
      await signInPage.getByTestId("demo-password").fill("not-the-password");
      await signInPage.getByTestId("demo-sign-in").click();
      await must("A wrong password gave no message on the sign-in page.", () => expect(error).toBeVisible());
      return (await error.innerText()).trim();
    };
    const first = await tryWrong();
    for (const problem of messageProblems("After a wrong password, the message", first)) control.note(problem);
    if (new URL(signInPage.url()).origin !== ISSUER_ORIGIN) throw new Finding("A wrong password left the sign-in page.");
    let last = first;
    for (let attempt = 2; attempt <= 7 && !/too many/i.test(last); attempt += 1) last = await tryWrong();
    if (!/too many|locked/i.test(last)) {
      throw new Finding(`After seven wrong passwords the sign-in page still only says “${last}”: there is no lockout.`);
    }
    for (const problem of messageProblems("Once the account is locked, the message", last)) control.note(problem);
    if (!/\d|minute|second/i.test(last)) {
      control.note(`The lockout message “${last}” does not say how long to wait before trying again.`);
    }
  });
  await signedOut.close();

  /* ---------- Signed in as an admin for the rest ---------- */
  recorder.watch(context, page);
  try {
    await signIn(recorder, page, ACCOUNT);
  } catch (error) {
    await recorder.recordMissing(`The walk could not start: ${error instanceof Error ? error.message : String(error)}`);
    return;
  }

  /* ---------- The session removed, then expired, mid-use ---------- */
  await recorder.step("fault-session", ACCOUNT, async (control) => {
    control.allowResponse(401, /^\/api\//);
    control.allowConsole(/status of 401/);

    // Removed: the browser forgets the session (as when its storage is cleared), then the reader reloads.
    await mainNav(page).getByRole("link", { name: "Customers" }).click();
    await must("The Customers page did not open.", () => expect(page.getByRole("heading", { level: 1, name: "Customers" })).toBeVisible());
    await page.evaluate(() => {
      sessionStorage.clear();
    });
    await page.reload();
    const signInButton = page.getByRole("button", { name: "Sign in" });
    if (!(await holds(() => expect(signInButton).toBeVisible({ timeout: 15_000 })))) {
      await judgePage(page, control, "After the session was removed and the page reloaded");
      throw new Finding("After the session was removed and the page reloaded, the reader was not offered a way to sign in again.");
    }
    await judgePage(page, control, "After the session was removed and the page reloaded");
    await signInButton.click();
    await must("Sign in did not open the sign-in page.", () => page.waitForURL((url) => url.origin === ISSUER_ORIGIN));
    await chooseAccount(page, ACCOUNT);
    await must("Signing in again did not return to the app.", () =>
      page.waitForURL((url) => url.origin !== ISSUER_ORIGIN && !url.pathname.startsWith("/auth/"), { timeout: 20_000 }),
    );
    if (new URL(page.url()).pathname !== "/customers") {
      control.note(
        `After the session was removed, signing in again led to ${new URL(page.url()).pathname}, not back to Customers where the reader was.`,
      );
    }

    // Expired: the API stops accepting the token the app holds, as it does once a token expires.
    // First the reader settles on the page they came back to.
    await must("The page did not finish loading after signing in again.", async () => {
      await expect(page.locator("h1").first()).toBeVisible({ timeout: 15_000 });
      await page.waitForLoadState("networkidle");
    });
    await settleLoading(page, 10_000);
    await page.route(API, async (route: Route) => {
      await route.continue({ headers: { ...route.request().headers(), authorization: "Bearer expired" } });
    });
    await mainNav(page).getByRole("link", { name: "Audit log" }).click();
    const toIssuer = await holds(() => page.waitForURL((url) => url.origin === ISSUER_ORIGIN, { timeout: 15_000 }));
    await page.unroute(API);
    if (!toIssuer) {
      await settleLoading(page, 5_000);
      await judgePage(page, control, "After the session expired");
      throw new Finding("After the session expired, the app neither asked the reader to sign in again nor said the session had ended.");
    }
    await chooseAccount(page, ACCOUNT);
    await must("Signing in after the session expired did not return to the app.", () =>
      page.waitForURL((url) => url.origin !== ISSUER_ORIGIN && !url.pathname.startsWith("/auth/"), { timeout: 20_000 }),
    );
    if (new URL(page.url()).pathname !== "/admin/audit") {
      control.note(
        `After the session expired, signing in again led to ${new URL(page.url()).pathname}, not to the Audit log the reader had asked for.`,
      );
    }
    await settleLoading(page, 10_000);
    await judgePage(page, control, "After signing in again");
  });

  /* ---------- Uploads that must be refused ---------- */
  await page.goto("/profiles");
  await recorder.step("fault-upload-notcsv", ACCOUNT, async (control) => {
    // The first bytes of a PNG image, sent under an image name and type.
    const png = Buffer.from("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489", "hex");
    await refusedUpload(page, control, { name: "photo.png", mimeType: "image/png", buffer: png }, "an image instead of a CSV file");
  });
  await recorder.step("fault-upload-empty", ACCOUNT, async (control) => {
    await refusedUpload(page, control, { name: "empty.csv", mimeType: "text/csv", buffer: Buffer.alloc(0) }, "an empty file");
  });
  await recorder.step("fault-upload-column", ACCOUNT, async (control) => {
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
    await mainNav(page).getByRole("link", { name: "Try it" }).click();
    const sample = (await downloadSample(page, "planted-trait")).toString("utf8");
    const lines = sample.split(/\r?\n/).filter((line) => line !== "");
    const header = (lines[0] ?? "").split(",");
    const drop = header.indexOf("channel");
    if (drop < 0) throw new Finding("The planted-trait sample has no channel column to leave out.");
    const csv = lines.map((line) => line.split(",").filter((_, index) => index !== drop).join(",")).join("\n");
    await mainNav(page).getByRole("link", { name: "Profiles" }).click();
    await refusedUpload(
      page,
      control,
      { name: "missing-channel.csv", mimeType: "text/csv", buffer: Buffer.from(`${csv}\n`) },
      "a file missing the channel column",
    );
  });

  /* ---------- A build interrupted by closing the page ---------- */
  let working = page;
  await recorder.step("fault-build-interrupted", ACCOUNT, async (control) => {
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
    await working.goto("/profiles");
    const profileRows = working.locator("table.profiles tbody tr");
    await must("The Profiles page did not list its profiles.", () => expect(profileRows.first()).toBeVisible({ timeout: 15_000 }));
    const before = await profileRows.count();
    const { row, name } = await acceptedRow(working);
    await row.getByRole("button", { name: "Build profile" }).click();
    await holds(() => expect(row.getByRole("button", { name: "Building…" })).toBeVisible({ timeout: 5_000 }));
    await working.close();

    working = await context.newPage();
    recorder.watch(context, working);
    await working.goto("/profiles");
    // The session belongs to the closed tab, so a reopened page asks the reader to sign in again.
    const signInAgain = working.getByRole("button", { name: "Sign in" });
    if (await holds(() => expect(signInAgain).toBeVisible({ timeout: 5_000 }))) {
      await signInAgain.click();
      await must("Sign in on the reopened page did not open the sign-in page.", () =>
        working.waitForURL((url) => url.origin === ISSUER_ORIGIN),
      );
      await chooseAccount(working, ACCOUNT);
      await must("Signing in on the reopened page did not return to the app.", () =>
        working.waitForURL((url) => url.origin !== ISSUER_ORIGIN && !url.pathname.startsWith("/auth/"), { timeout: 20_000 }),
      );
      if (new URL(working.url()).pathname !== "/profiles") await working.goto("/profiles");
    }
    await must("The Profiles page did not open again.", () =>
      expect(working.getByRole("heading", { level: 1, name: "Profiles and datasets" })).toBeVisible(),
    );
    // A reader who comes back gives it a moment, then reloads once.
    await working.waitForTimeout(3_000);
    await working.reload();
    await settleLoading(working, 10_000);
    await judgePage(working, control, "After reopening the page during a build");
    const rows = working.locator("table.profiles tbody tr");
    await holds(() => expect(rows.first()).toBeVisible({ timeout: 10_000 }));
    const after = await rows.count();
    const datasetRow = working.getByTestId("dataset-accepted").filter({ hasText: name }).first();
    const mentionsBuild = /build/i.test(await datasetRow.innerText().catch(() => ""));
    if (after <= before) {
      control.note(
        mentionsBuild
          ? `After the page was closed during the build of “${name}” and opened again, no new profile is listed.`
          : `After the page was closed during the build of “${name}” and opened again, Profiles shows no new profile and nothing about that build: the reader cannot tell whether it finished, failed or is still running, or whether to build again.`,
      );
    }
  });

  /* ---------- The daily decision-model limit reached ---------- */
  await recorder.step("fault-limit", ACCOUNT, async (control) => {
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
    control.allowResponse(429, /\/profiles$/);
    control.allowConsole(/status of 429/);
    const refusal = limitRefusal();
    await working.route(/\/api\/(.+\/)?profiles$/, async (route: Route) => {
      if (route.request().method() !== "POST") {
        await route.fallback();
        return;
      }
      await route.fulfill({
        status: 429,
        contentType: "application/problem+json",
        headers: { "Retry-After": String(refusal.retryAfter), "X-Request-ID": "walkthrough-limit" },
        body: JSON.stringify(refusal.body),
      });
    });
    // The real API records the refused build as failed, with the same message, on its event stream.
    await working.route(/\/api\/(.+\/)?builds\/[^/]+\/events$/, async (route: Route) => {
      const done = { status: "failed", profile_id: null, error: refusal.message };
      await route.fulfill({
        status: 200,
        contentType: "text/event-stream",
        headers: { "Cache-Control": "no-store" },
        body: `event: done\ndata: ${JSON.stringify(done)}\n\n`,
      });
    });
    try {
      await working.goto("/profiles");
      const { row, name } = await acceptedRow(working);
      await row.getByRole("button", { name: "Build profile" }).click();
      const alert = row.getByRole("alert");
      if (!(await holds(() => expect(alert).toBeVisible({ timeout: 15_000 })))) {
        throw new Finding(`Building “${name}” with the daily limit reached showed no message in its row.`);
      }
      await working.waitForTimeout(1_000);
      const live = row.getByTestId("live-build");
      if ((await live.count()) > 0 && (await live.getByRole("status").innerText()).includes("Building…")) {
        control.note("With the daily limit reached, the Live build region still says “Building…” after the build was refused.");
      }
      await judgePage(working, control, "With the daily decision limit reached");
    } finally {
      await working.unrouteAll({ behavior: "ignoreErrors" });
    }
  });

  /* ---------- The API unreachable ---------- */
  await recorder.step("fault-unreachable", ACCOUNT, async (control) => {
    control.allowResponse(0, /^\/api\//);
    control.allowConsole(/ERR_CONNECTION_REFUSED|Failed to load resource/);
    await working.route(API, (route: Route) => route.abort("connectionrefused"));
    try {
      await working.goto("/profiles");
      // The app retries twice before it gives up; a reader waits about as long.
      await settleLoading(working, 20_000);
      await judgePage(working, control, "With the API unreachable");
      if ((await working.getByRole("alert").count()) === 0) {
        control.note("With the API unreachable, the page shows no message that anything is wrong.");
      }
    } finally {
      await working.unrouteAll({ behavior: "ignoreErrors" });
    }
  });

  /* ---------- Two admins: one resets the workspace while the other has a profile open ---------- */
  await recorder.step("fault-two-admins", ACCOUNT, async (control) => {
    if (!MAY_MUTATE) throw new NotApplicable(NO_MUTATION);
    control.allowResponse(404, PROFILE_API_PATH);
    control.allowResponse(404, /\/customers/);
    control.allowConsole(/status of 404/);
    await working.goto("/profiles");
    const link = working.locator("table.profiles tbody tr a.cell-title").first();
    await must("The Profiles page lists no profile to open.", () => expect(link).toBeVisible({ timeout: 15_000 }));
    await link.click();
    await must("The profile did not open.", () => expect(working.locator(".profile-head h1")).toBeVisible({ timeout: 15_000 }));

    const other = await freshContext(browser);
    try {
      const otherPage = await other.newPage();
      recorder.watch(other, otherPage);
      await signIn(recorder, otherPage, ACCOUNT);
      await mainNav(otherPage).getByRole("link", { name: "Workspace" }).click();
      const slug = (await otherPage.locator("label code").first().innerText()).trim();
      await otherPage.getByLabel(/to confirm/).fill(slug);
      await otherPage.getByRole("button", { name: "Reset workspace" }).click();
      await must("The second admin's reset did not report that the workspace was reset.", () =>
        expect(otherPage.getByTestId("workspace-outcome")).toContainText("Workspace reset", { timeout: 30_000 }),
      );
    } finally {
      recorder.watch(context, working);
      await other.close();
    }

    // The first admin carries on: chooses a citation, then reloads, as one does on coming back to a tab.
    await working.locator("section.summary .claim button.cite").first().click();
    await working.reload();
    await settleLoading(working, 15_000);
    await judgePage(working, control, "After the other admin reset the workspace and the profile was reloaded");
    if ((await working.getByRole("alert").count()) === 0 && (await working.locator(".profile-head h1").count()) > 0) {
      control.note("After the other admin reset the workspace, the deleted profile is still shown as if it existed.");
    }
  });
});
