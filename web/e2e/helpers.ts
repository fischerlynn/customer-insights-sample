import { readFileSync } from "node:fs";
import { expect, type Page } from "@playwright/test";

export const ISSUER_ORIGIN = process.env.E2E_ISSUER_URL ?? "http://localhost:9000";

export type DemoUser = "orchard-analyst" | "orchard-admin" | "harbor-analyst" | "harbor-admin";

/**
 * Password mode, for running this suite against a hosted demo: the path of a
 * JSON file of `{ "<username>": "<password>" }`. The file is never committed.
 * Unset (the local stack): the issuer's open mode, where picking a user signs in.
 */
const PASSWORDS_FILE = process.env.E2E_DEMO_PASSWORDS_FILE;
const passwords: Partial<Record<DemoUser, string>> | null = PASSWORDS_FILE
  ? (JSON.parse(readFileSync(PASSWORDS_FILE, "utf8")) as Partial<Record<DemoUser, string>>)
  : null;

export const PASSWORD_MODE = passwords !== null;

/** Opens the app and follows "Sign in" to the issuer's page. */
export async function openSignInPage(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.origin === ISSUER_ORIGIN);
}

/** Signs in through the issuer's page, the way a person would. */
export async function signInAs(page: Page, username: DemoUser): Promise<void> {
  await openSignInPage(page);
  // Open mode: this is a submit button. Password mode: it selects the account.
  await page.getByTestId(`demo-user-${username}`).click();
  if (passwords) {
    const password = passwords[username];
    if (!password) throw new Error(`No password for ${username} in E2E_DEMO_PASSWORDS_FILE`);
    await page.getByTestId("demo-password").fill(password);
    await page.getByTestId("demo-sign-in").click();
  }
  await page.waitForURL("**/profiles");
  await expect(page.getByRole("heading", { level: 1, name: "Profiles" })).toBeVisible();
}
