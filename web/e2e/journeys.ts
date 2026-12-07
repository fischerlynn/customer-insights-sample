import { expect, type Locator, type Page } from "@playwright/test";
import { PASSWORD_MODE } from "./helpers";

/** Against a hosted demo (password mode), a spec that changes data runs only with E2E_ALLOW_MUTATION=1. */
export const MAY_MUTATE = !PASSWORD_MODE || process.env.E2E_ALLOW_MUTATION === "1";
export const NO_MUTATION = "changes data: set E2E_ALLOW_MUTATION=1 to run against a hosted demo";

export const ORCHARD_DATASET = "Orchard purchase history";
export const PROFILE_PATH = /\/profiles\/[0-9a-f-]{36}$/;

const API_BASE = "/api/v1";
const BUILD_TIMEOUT = 150_000;

/** The signed-in user's access token, as the web app keeps it in session storage. */
export async function accessToken(page: Page): Promise<string> {
  const token = await page.evaluate(() => {
    for (let i = 0; i < window.sessionStorage.length; i += 1) {
      const key = window.sessionStorage.key(i);
      if (key?.startsWith("oidc.user:")) {
        const stored = JSON.parse(window.sessionStorage.getItem(key) ?? "{}") as { access_token?: string };
        return stored.access_token ?? null;
      }
    }
    return null;
  });
  if (!token) throw new Error("No signed-in user in session storage");
  return token;
}

/** Calls the API as the signed-in user. */
export async function apiRequest(page: Page, method: "GET" | "POST", path: string) {
  const headers = { Authorization: `Bearer ${await accessToken(page)}` };
  return page.request.fetch(`${API_BASE}${path}`, { method, headers });
}

/** A sample file, as the Try it page serves it. */
export async function sampleCsv(page: Page, name: string): Promise<Buffer> {
  const response = await apiRequest(page, "GET", `/samples/${name}.csv`);
  expect(response.status()).toBe(200);
  return response.body();
}

/** A dataset name no other run or spec uses. */
export function uniqueName(prefix: string): string {
  return `${prefix} e2e ${String(Date.now())}-${Math.random().toString(36).slice(2, 7)}`;
}

/** Uploads a file through the Profiles page's form and returns the result shown for it. */
export async function uploadFile(
  page: Page,
  file: { name: string; mimeType: string; buffer: Buffer },
  datasetName: string,
): Promise<Locator> {
  if (!new URL(page.url()).pathname.endsWith("/profiles")) await page.goto("/profiles");
  const form = page.getByRole("form", { name: "Upload a dataset" });
  await form.getByLabel("CSV file").setInputFiles(file);
  await form.getByLabel("Dataset name").fill(datasetName);
  await form.getByRole("button", { name: "Upload" }).click();
  const result = page.locator(".upload__result").filter({ hasText: `“${datasetName}”` });
  await expect(result).toBeVisible({ timeout: 60_000 });
  return result;
}

/** The datasets table row of a dataset. */
export function datasetRow(page: Page, datasetName: string): Locator {
  return page.locator("table.datasets tbody tr").filter({ hasText: datasetName }).first();
}

/** Builds a profile from a dataset row, opens it and returns its path. */
export async function buildAndOpen(page: Page, row: Locator): Promise<string> {
  await row.getByRole("button", { name: "Build profile" }).click();
  const panel = row.getByRole("region", { name: "Live build" });
  await expect(panel.getByRole("status")).toContainText("Build succeeded", { timeout: BUILD_TIMEOUT });
  await panel.getByRole("link", { name: "Open the profile" }).click();
  await expect(page).toHaveURL(PROFILE_PATH);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  return new URL(page.url()).pathname;
}

/** The status pill in the profile page's header. */
export function profileStatus(page: Page): Locator {
  return page.locator(".profile-head .pill");
}
