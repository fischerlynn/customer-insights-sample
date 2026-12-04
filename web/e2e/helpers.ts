import { expect, type Page } from "@playwright/test";

export const ISSUER_ORIGIN = process.env.E2E_ISSUER_URL ?? "http://localhost:9000";

export type DemoUser = "orchard-analyst" | "orchard-admin" | "harbor-analyst" | "harbor-admin";

/** Signs in through the development issuer's page, the way a person would. */
export async function signInAs(page: Page, username: DemoUser): Promise<void> {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.waitForURL((url) => url.origin === ISSUER_ORIGIN);
  await page.getByTestId(`demo-user-${username}`).click();
  await page.waitForURL("**/profiles");
  await expect(page.getByRole("heading", { level: 1, name: "Profiles" })).toBeVisible();
}
