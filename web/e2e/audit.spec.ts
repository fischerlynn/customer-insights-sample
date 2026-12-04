import { expect, test } from "@playwright/test";
import { signInAs } from "./helpers";

test.describe("audit log access", () => {
  test("an analyst has no audit link and is turned away from the page", async ({ page }) => {
    await signInAs(page, "orchard-analyst");
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link", { name: "Customers" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Audit log" })).toHaveCount(0);

    await page.goto("/admin/audit");
    await expect(page.getByRole("heading", { name: "This page is for admins" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Verify chain" })).toHaveCount(0);
  });

  test("an admin opens the audit log and the chain verifies", async ({ page }) => {
    await signInAs(page, "orchard-admin");
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Audit log" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Audit log" })).toBeVisible();
    await expect(page.locator("table.audit tbody tr").first()).toBeVisible();

    await page.getByRole("button", { name: "Verify chain" }).click();
    const result = page.getByTestId("verify-result");
    await expect(result).toHaveAttribute("data-valid", "true");
    await expect(result).toContainText("Chain valid");
  });
});
