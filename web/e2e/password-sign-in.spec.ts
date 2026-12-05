import { expect, test } from "@playwright/test";
import { ISSUER_ORIGIN, PASSWORD_MODE, openSignInPage } from "./helpers";

// Runs only against a hosted demo (E2E_DEMO_PASSWORDS_FILE set). The local
// stack runs the issuer in open mode, which has no passwords to check.
test.describe("password sign-in on a hosted demo", () => {
  test.skip(!PASSWORD_MODE, "the issuer is in open mode");

  test("the sign-in page says what it is", async ({ page }) => {
    await openSignInPage(page);
    await expect(page.getByTestId("dev-issuer-banner")).toContainText(
      "Not a production identity provider",
    );
  });

  test("a wrong password is refused and nobody is signed in", async ({ page }) => {
    await openSignInPage(page);
    await page.getByTestId("demo-user-harbor-analyst").check();
    await page.getByTestId("demo-password").fill("not-the-password");
    await page.getByTestId("demo-sign-in").click();
    await expect(page.getByTestId("sign-in-error")).toBeVisible();
    expect(new URL(page.url()).origin).toBe(ISSUER_ORIGIN);

    await page.goto("/profiles");
    await expect(page.getByRole("button", { name: "Sign in" })).toBeVisible();
  });

  test("an account cannot be chosen without its password", async ({ page }) => {
    await openSignInPage(page);
    await page.getByTestId("demo-user-orchard-admin").check();
    await page.getByTestId("demo-sign-in").click();
    // The browser blocks the empty required field; nothing was submitted.
    expect(new URL(page.url()).origin).toBe(ISSUER_ORIGIN);
    await expect(page.getByTestId("demo-password")).toBeVisible();
  });

  test("the password-less token shortcut is switched off", async ({ request }) => {
    const response = await request.post(`${ISSUER_ORIGIN}/dev/token`, {
      data: { username: "orchard-admin" },
    });
    expect(response.status()).toBe(404);
  });
});
