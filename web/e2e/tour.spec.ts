import { expect, test, type Locator, type Page } from "@playwright/test";
import { type DemoUser, PASSWORD_MODE, signInAs } from "./helpers";

// Follows the demo guide step by step through its own "Take me there" links, so the
// guide cannot drift from the app without this failing. Building a profile changes
// data, so against a hosted demo (password mode) that step runs only when E2E_ALLOW_MUTATION=1.
const MAY_MUTATE = !PASSWORD_MODE || process.env.E2E_ALLOW_MUTATION === "1";

function guide(page: Page): Locator {
  return page.getByRole("complementary", { name: "Demo guide" });
}

function guideStep(page: Page, id: string): Locator {
  return guide(page).getByTestId(`guide-step-${id}`);
}

async function takeMeThere(page: Page, id: string): Promise<Locator> {
  const step = guideStep(page, id);
  await step.getByRole("link", { name: "Take me there" }).click();
  return step;
}

async function tickByHand(step: Locator): Promise<void> {
  await expect(step.locator(".guide-step__state")).toHaveText("Status: To do");
  await step.getByRole("checkbox").check();
  await expect(step.locator(".guide-step__state")).toHaveText("Status: Done");
}

const ADMIN_STEPS = [
  "signed-in",
  "summary",
  "build-record",
  "privacy-gate",
  "export",
  "live-build",
  "experiments",
  "audit-chain",
  "other-tenant",
] as const;
const ANALYST_STEPS = ADMIN_STEPS.filter((id) => id !== "export" && id !== "audit-chain");

interface Account {
  user: DemoUser;
  tenant: string;
  /** The same role in the other tenant, for the last step. */
  other: DemoUser;
  otherTenant: string;
  admin: boolean;
  /** An accepted dataset in this tenant. */
  dataset: string;
  /** What the step-2 link opens in this tenant as seeded. */
  profileStatus: "Published" | "Validated";
}

const ORCHARD_ADMIN: Account = {
  user: "orchard-admin",
  tenant: "Orchard Demo Retail",
  other: "harbor-admin",
  otherTenant: "Harbor Demo Travel",
  admin: true,
  dataset: "Orchard purchase history",
  profileStatus: "Published",
};
const HARBOR_ANALYST: Account = {
  user: "harbor-analyst",
  tenant: "Harbor Demo Travel",
  other: "orchard-analyst",
  otherTenant: "Orchard Demo Retail",
  admin: false,
  dataset: "Harbor booking history",
  profileStatus: "Validated",
};

/**
 * Walks the guide in the order the panel prints it, one step after another, doing what each
 * step says. Every step the account is shown is followed; none is skipped or moved.
 */
async function followTheGuide(page: Page, account: Account): Promise<void> {
  await signInAs(page, account.user);

  // The guide is a labelled side panel, not a dialog, and says what it does not prove.
  const panel = guide(page);
  await expect(panel).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(panel).toContainText("None of this is strict proof");
  await expect(panel).toContainText("run the public repository locally");

  // Only the steps this account can do are listed, and progress counts out of those.
  const expected: readonly string[] = account.admin ? ADMIN_STEPS : ANALYST_STEPS;
  const items = panel.getByRole("list", { name: "Demo guide steps" }).getByRole("listitem");
  await expect(items).toHaveCount(expected.length);
  const printed = await items.evaluateAll((list) =>
    list.map((item) => (item.getAttribute("data-testid") ?? "").replace(/^guide-step-/, "")),
  );
  expect(printed).toEqual(expected);
  await expect(panel.locator(".guide__progress")).toHaveText(new RegExp(`^\\d+ of ${String(expected.length)} steps done$`));
  if (account.admin) {
    await expect(panel.getByTestId("guide-role-note")).toHaveCount(0);
  } else {
    await expect(panel.getByTestId("guide-role-note")).toHaveText("Admins see 2 more steps: exporting data and verifying the audit log.");
  }

  let profilePath = "";
  for (const [index, id] of printed.entries()) {
    const step = guideStep(page, id);
    await expect(step.locator(".guide-step__number")).toHaveText(`${String(index + 1)}.`);
    await takeMeThere(page, id);

    switch (id) {
      case "signed-in": {
        // 1. Who you are signed in as, and which tenant.
        await expect(page).toHaveURL(/\/profiles$/);
        await expect(page.getByTestId("tenant-name")).toHaveText(account.tenant);
        await expect(page.locator(".session__role")).toHaveText(account.admin ? "Admin" : "Analyst");
        await expect(step.getByRole("checkbox")).toBeChecked();
        break;
      }
      case "summary": {
        // 2. The profile the step names: every sentence cites evidence; a citation leads to it.
        await expect(step.locator(".guide-step__what")).toContainText(`marked ${account.profileStatus}`);
        await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]{36}$/);
        profilePath = new URL(page.url()).pathname;
        await expect(page.locator(".profile-head .pill")).toHaveText(account.profileStatus);
        const summary = page.locator("section.summary");
        const claims = summary.locator(".claim");
        await expect(claims.first()).toBeVisible();
        for (const claim of await claims.all()) {
          await expect(claim.locator("button.cite").first()).toBeVisible();
        }
        await summary.locator(".claim button.cite").first().click();
        await expect(page.locator("li.evidence[data-active]")).toBeFocused();
        await expect(step.getByRole("checkbox")).toBeChecked();
        break;
      }
      case "build-record": {
        // 3. The stored build record: four checks per sentence and the decision score.
        await expect(page).toHaveURL(`${profilePath}#build-timeline-heading`);
        await expect(page.locator("#build-timeline-heading")).toBeInViewport();
        const sentence = page
          .getByRole("list", { name: "Summary sentences and their checks" })
          .locator("li.build-sentence")
          .first();
        await expect(sentence.getByRole("list", { name: "Checks for sentence 1" }).getByRole("listitem")).toHaveCount(4);
        await expect(sentence).toContainText("Decision score");
        await tickByHand(step);
        break;
      }
      case "privacy-gate": {
        // 4. The privacy gate: this tenant's upload with identifiers was rejected, with its reasons.
        await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
        const rejected = page.getByTestId("dataset-rejected").first();
        await expect(rejected.locator(".pill")).toHaveText("Rejected");
        await expect(
          rejected.getByRole("list", { name: "Reasons the file was rejected" }).getByRole("listitem").first(),
        ).toBeVisible();
        await tickByHand(step);
        break;
      }
      case "export": {
        // 5. Export the data as an admin.
        await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
        const row = page.getByTestId("dataset-accepted").filter({ hasText: account.dataset }).first();
        const downloading = page.waitForEvent("download");
        await row.getByRole("button", { name: `Export CSV of ${account.dataset}` }).click();
        expect((await downloading).suggestedFilename()).toBe(`${account.dataset.replaceAll(" ", "-")}.csv`);
        await tickByHand(step);
        break;
      }
      case "live-build": {
        // 6 (admins), 5 (analysts). Build a profile and watch the stages arrive live.
        await expect(page).toHaveURL(/\/profiles#datasets-heading$/);
        const row = page.getByTestId("dataset-accepted").filter({ hasText: account.dataset }).first();
        if (MAY_MUTATE) {
          await row.getByRole("button", { name: "Build profile" }).click();
          const live = row.getByRole("region", { name: "Live build" });
          await expect(
            live.getByRole("list", { name: "Live build stages" }).locator("li.build-stage").first(),
          ).toBeVisible({ timeout: 30_000 });
          await expect(live.getByRole("link", { name: "Open the profile" })).toBeVisible({ timeout: 120_000 });
          // After a build the step-2 link still opens a profile with the status it names.
          await expect(guideStep(page, "summary").locator(".guide-step__what")).toContainText(
            `marked ${account.profileStatus}`,
          );
        } else {
          await expect(row.getByRole("button", { name: "Build profile" })).toBeVisible();
        }
        await tickByHand(step);
        break;
      }
      case "experiments": {
        // The experiments on Try it: a planted trait, and shuffled history that fails the holdout.
        await expect(page.getByRole("heading", { level: 1, name: "Try it with sample files" })).toBeVisible();
        await expect(page.getByTestId("sample-planted-trait")).toContainText("Expected result");
        await expect(page.getByTestId("sample-shuffled-history")).toContainText("fails its holdout test");
        await expect(step.getByRole("checkbox")).toBeChecked();
        break;
      }
      case "audit-chain": {
        // 8 (admins). The audit log: the chain verifies, and the step ticks itself.
        await expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible();
        await expect(step.getByRole("checkbox")).not.toBeChecked();
        await page.getByRole("button", { name: "Verify chain" }).click();
        await expect(page.getByTestId("verify-result")).toHaveAttribute("data-valid", "true");
        await expect(step.getByRole("checkbox")).toBeChecked();
        break;
      }
      case "other-tenant": {
        // Last. The profile's address, then sign out and try it as the other tenant: not found.
        await expect(page).toHaveURL(/\/profiles\/[0-9a-f-]{36}$/);
        const address = new URL(page.url()).pathname;
        await tickByHand(step);
        await expect(guide(page).locator(".guide__progress")).toHaveText(
          `${String(expected.length)} of ${String(expected.length)} steps done`,
        );
        await page.getByRole("button", { name: "Sign out" }).click();
        await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();

        await signInAs(page, account.other);
        await expect(page.getByTestId("tenant-name")).toHaveText(account.otherTenant);
        // Progress is kept in the browser across the sign-out.
        await expect(guideStep(page, "other-tenant").getByRole("checkbox")).toBeChecked();
        const apiResponse = page.waitForResponse(
          (response) => response.url().includes("/api/") && response.url().includes(address),
        );
        await page.goto(address);
        expect((await apiResponse).status()).toBe(404);
        await expect(page.getByRole("alert")).toContainText("The profile could not be loaded");
        break;
      }
      default:
        throw new Error(`The tour has no reading of guide step ${id}.`);
    }
  }
}

test("an admin follows the demo guide from start to finish, in its printed order", async ({ page }) => {
  test.setTimeout(240_000);
  await followTheGuide(page, ORCHARD_ADMIN);

  // The guide collapses and stays collapsed after a reload.
  await guide(page).getByRole("button", { name: "Hide guide" }).click();
  await expect(guide(page).getByRole("list", { name: "Demo guide steps" })).toBeHidden();
  await page.reload();
  await expect(guide(page).getByRole("button", { name: "Show guide" })).toHaveAttribute("aria-expanded", "false");
});

test("an analyst follows the demo guide, shown only the steps an analyst can do", async ({ page }) => {
  test.setTimeout(240_000);
  await followTheGuide(page, HARBOR_ANALYST);
});
