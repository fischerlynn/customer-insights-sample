import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { expect, type Locator, type Page } from "@playwright/test";
import { signInAs, type DemoUser } from "../e2e/helpers";
import { Finding, must, type Displayed, type Walk } from "./recorder";

export const TENANT: Record<DemoUser, string> = {
  "orchard-analyst": "Orchard Demo Retail",
  "orchard-admin": "Orchard Demo Retail",
  "harbor-analyst": "Harbor Demo Travel",
  "harbor-admin": "Harbor Demo Travel",
};

/** A demo account's password in password mode (E2E_DEMO_PASSWORDS_FILE); null on the local stack. */
export function demoPassword(account: DemoUser): string | null {
  const file = process.env.E2E_DEMO_PASSWORDS_FILE;
  if (!file) return null;
  const passwords = JSON.parse(readFileSync(file, "utf8")) as Partial<Record<DemoUser, string>>;
  return passwords[account] ?? null;
}

/** On the issuer's sign-in page, chooses the account (and types its password in password mode). */
export async function chooseAccount(page: Page, account: DemoUser): Promise<void> {
  const choice = page.getByTestId(`demo-user-${account}`);
  await must("The sign-in page does not offer the demo account.", () => expect(choice).toBeVisible({ timeout: 15_000 }));
  const password = page.getByTestId("demo-password");
  if ((await password.count()) === 0) {
    await choice.click();
    return;
  }
  const secret = demoPassword(account);
  if (!secret) throw new Finding("The sign-in page asks for a password, and this run has none for the account.");
  await choice.check();
  await password.fill(secret);
  await page.getByTestId("demo-sign-in").click();
}

export const isAdmin = (account: DemoUser): boolean => account.endsWith("-admin");

export const PROFILE_PATH = /^\/profiles\/[0-9a-f-]{36}$/;
/** The API path of one profile, as the not-found check of another tenant requests it. */
export const PROFILE_API_PATH = /\/profiles\/[0-9a-f-]{36}$/;

/** Signs in through the issuer as a person would, and tells the recorder when the app has loaded. */
export async function signIn(walk: Walk, page: Page, account: DemoUser): Promise<void> {
  walk.appLoaded = false;
  await must(`Signing in as ${account} did not reach the Profiles page.`, () => signInAs(page, account));
  walk.appLoaded = true;
}

export function mainNav(page: Page): Locator {
  return page.getByRole("navigation", { name: "Main" });
}

/** Every value on a profile page that the results check compares, as the exact text shown. */
export async function readProfile(page: Page, account: string): Promise<Displayed> {
  await must("The profile page did not finish loading.", async () => {
    await expect(page.locator(".profile-head h1")).toBeVisible();
    await expect(page.locator("section.summary")).toBeVisible();
    await expect(page.locator(".gate__verdict")).toBeVisible();
  });
  const shown = await page.evaluate(() => {
    const text = (node: Element | null | undefined): string =>
      (node?.textContent ?? "").replace(/[ \t\r\n]+/g, " ").trim();
    const visibleText = (node: Element | null | undefined): string => {
      if (!node) return "";
      const copy = node.cloneNode(true) as Element;
      copy.querySelectorAll(".visually-hidden").forEach((hidden) => {
        hidden.remove();
      });
      return text(copy);
    };
    const orNull = (value: string): string | null => (value === "" || value === "—" ? null : value);

    const summary = document.querySelector("section.summary");
    const sentences = Array.from(summary?.querySelectorAll("li.claim") ?? []).map((claim) => ({
      text: text(claim.querySelector(".claim__text")),
      evidence: Array.from(claim.querySelectorAll("button.cite")).map((cite) => Number(text(cite))),
    }));

    const evidence = Array.from(document.querySelectorAll("ol.evidence-list > li.evidence")).map((item) => {
      const meta = text(item.querySelector(".evidence__meta"));
      const [kind = "", n] = meta.split(/, n = /);
      const values: Record<string, string> = {};
      item.querySelectorAll("dl.evidence__values > div").forEach((pair) => {
        values[text(pair.querySelector("dt"))] = text(pair.querySelector("dd"));
      });
      return {
        number: Number(text(item.querySelector(".evidence__number"))),
        label: visibleText(item.querySelector(".evidence__label")),
        kind,
        n: n ?? null,
        suppressed: item.hasAttribute("data-suppressed"),
        values,
      };
    });

    const figure = text(document.querySelector(".cohort__figure"));
    const cohortMatch = /^(.+?) of (.+?) customers \((.+)\)$/.exec(figure);
    const cohort = {
      valuable: text(document.querySelector(".cohort__number")),
      total: cohortMatch?.[2] ?? "",
      share: cohortMatch?.[3] ?? "",
    };

    const traits = Array.from(document.querySelectorAll("table.traits tbody tr")).map((row) => {
      const suppressed = row.hasAttribute("data-suppressed");
      const cells = Array.from(row.querySelectorAll("td"));
      const sizes = suppressed ? [] : text(cells[3]).split(" / ");
      return {
        label: text(row.querySelector(".trait__label")),
        suppressed,
        share_valuable: suppressed ? null : orNull(text(cells[0])),
        share_all: suppressed ? null : orNull(text(cells[1])),
        lift: suppressed ? null : orNull(text(cells[2]?.querySelector(".lift__value") ?? cells[2])),
        n_valuable: suppressed ? null : orNull(sizes[0] ?? ""),
        n_all: suppressed ? null : orNull(sizes[1] ?? ""),
      };
    });

    const gate = document.querySelector("section.gate");
    const verdictLine = text(gate?.querySelector(".gate__verdict span:not(.verdict)"));
    const facts: Record<string, string> = {};
    gate?.querySelectorAll("dl.facts > div").forEach((pair) => {
      facts[text(pair.querySelector("dt"))] = text(pair.querySelector("dd"));
    });
    const holdout = {
      verdict: text(gate?.querySelector(".gate__verdict .verdict")),
      lift: verdictLine.split(" ")[0] ?? "",
      threshold: /threshold of (\S+)/.exec(verdictLine)?.[1] ?? "",
      matched: facts["Matched customers"] ?? "",
      rate_matched: facts["Outcome rate, matched"] ?? "",
      rate_all: facts["Outcome rate, everyone"] ?? "",
    };

    const card = document.querySelector("section.gate[data-method]");
    const [rule, model] = Array.from(card?.querySelectorAll("table.versus tbody tr") ?? []);
    const promising = {
      in_use: rule?.hasAttribute("data-used") ? "rule" : model?.hasAttribute("data-used") ? "model" : "",
      statement: text(card?.querySelector(".gate__statement")),
      reason: text(card?.querySelector(".panel__sub")),
      caption: text(card?.querySelector("table.versus caption")),
      rule_precision: text(rule?.querySelectorAll("td")[0]),
      model_precision: text(model?.querySelectorAll("td")[0]),
      model_brier: text(model?.querySelectorAll("td")[1]),
    };

    return {
      dataset: text(document.querySelector(".profile-head h1")),
      status: text(document.querySelector(".profile-head .pill")),
      summary: {
        source: summary?.getAttribute("data-source") ?? "",
        validation: text(summary?.querySelector("details.checks > summary")),
        notice: orNull(text(summary?.querySelector(".notice .notice__title"))),
        sentences,
      },
      evidence,
      cohort,
      traits,
      holdout,
      windows: {
        built: text(document.querySelector('[data-window="built"] .windows__range')),
        tested: text(document.querySelector('[data-window="tested"] .windows__range')),
      },
      promising,
    };
  });
  return { account, export: null, ...shown };
}

/** The accepted dataset row with this exact name, on the Profiles page. */
export function datasetRow(page: Page, name: string): Locator {
  return page
    .getByTestId("dataset-accepted")
    .filter({ has: page.locator(".cell-title").getByText(name, { exact: true }) })
    .first();
}

/** An admin exports a dataset from its row and keeps the CSV beside the record. */
export async function exportDataset(walk: Walk, page: Page, row: Locator, name: string, file: string): Promise<void> {
  const button = row.getByRole("button", { name: `Export CSV of ${name}` });
  await must(`The row of “${name}” has no export control.`, () => expect(button).toBeVisible());
  const downloading = page.waitForEvent("download", { timeout: 30_000 });
  await button.click();
  const download = await must(`Exporting “${name}” did not download a file.`, () => downloading);
  await download.saveAs(join(walk.dir, file));
  await must(`After the export the row does not say the file was downloaded.`, () =>
    expect(row.getByRole("status")).toContainText("Downloaded"),
  );
}

/** Downloads a sample file from the Try it page, as a visitor would. */
export async function downloadSample(page: Page, sample: string): Promise<Buffer> {
  const item = page.getByTestId(`sample-${sample}`);
  await must(`Try it does not list ${sample}.csv.`, () => expect(item).toBeVisible());
  const downloading = page.waitForEvent("download", { timeout: 30_000 });
  await item.getByRole("button", { name: `Download ${sample}.csv` }).click();
  const download = await must(`Downloading ${sample}.csv from Try it did not give a file.`, () => downloading);
  return readFile(await download.path());
}

/** Uploads a CSV with the Profiles page's form and returns the result line it shows. */
export async function uploadCsv(page: Page, file: string, csv: Buffer, name: string): Promise<string> {
  const form = page.getByRole("form", { name: "Upload a dataset" });
  await must("The Profiles page shows no upload form.", () => expect(form).toBeVisible());
  await form.getByLabel("CSV file").setInputFiles({ name: file, mimeType: "text/csv", buffer: csv });
  await form.getByLabel("Dataset name").fill(name);
  await form.getByRole("button", { name: "Upload" }).click();
  const result = page.locator(".upload__result-title").filter({ hasText: `“${name}”` });
  const failed = page.locator(".upload").getByRole("alert");
  await must(`Uploading ${file} gave no result within a minute.`, () =>
    expect(result.or(failed).first()).toBeVisible({ timeout: 60_000 }),
  );
  if (await failed.first().isVisible()) {
    throw new Finding(`Uploading ${file} failed: the page says “${await failed.first().innerText()}”.`);
  }
  return result.innerText();
}

/** Chooses Build profile on a row, watches the live stages and returns the new profile's address. */
export async function buildFromRow(row: Locator, name: string): Promise<string> {
  await must(`The row of “${name}” has no Build profile button.`, () =>
    row.getByRole("button", { name: "Build profile" }).click(),
  );
  const live = row.getByRole("region", { name: "Live build" });
  const link = live.getByRole("link", { name: "Open the profile" });
  const refused = row.getByRole("alert").or(live.getByRole("status").filter({ hasText: "Build failed" }));
  await must(`After Build profile on “${name}”, no stage and no message appeared.`, () =>
    expect(live.locator("li.build-stage").first().or(refused).first()).toBeVisible({ timeout: 30_000 }),
  );
  if (await refused.first().isVisible()) {
    throw new Finding(`Build profile on “${name}” did not build: the page says “${(await refused.first().innerText()).trim()}”.`);
  }
  await must(`The build of “${name}” did not finish with a link to the new profile within two minutes.`, () =>
    expect(link.or(refused).first()).toBeVisible({ timeout: 120_000 }),
  );
  if (await refused.first().isVisible()) {
    throw new Finding(`The build of “${name}” failed: the page says “${(await refused.first().innerText()).trim()}”.`);
  }
  return (await link.getAttribute("href")) ?? "";
}

/** The status step 2 says its link opens, from the step's own words. */
export function statusTheStepNames(what: string): string | null {
  const marked = /\bmarked (Published|Validated|Failed validation)\b/.exec(what);
  if (marked) return marked[1] ?? null;
  return /\bpublished profile\b/i.test(what) ? "Published" : null;
}
