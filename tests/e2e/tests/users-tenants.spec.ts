import { test, expect } from "@playwright/test";
import { setDevToken } from "./bootstrap-dev-token";

/**
 * Users + Tenants admin flow — open the Users page, open the Tenants modal,
 * confirm the immortal `default` tenant is rendered and cannot be deleted.
 */
test.beforeEach(async ({ page }) => {
  await setDevToken(page);
});

test("users page loads and tenants modal shows immortal default", async ({ page }) => {
  await page.goto("/users");
  await expect(page.getByRole("heading", { name: /^Users$/i })).toBeVisible();

  // The Tenants button is only visible when /tenants reads succeed (admin).
  const tenantsBtn = page.getByRole("button", { name: /Tenants \(\d+\)/ });
  await expect(tenantsBtn).toBeVisible();
  await tenantsBtn.click();

  // The default tenant must be present and badged immortal.
  const defaultRow = page.locator("tr").filter({ hasText: "default" });
  await expect(defaultRow).toBeVisible();
  await expect(defaultRow.locator("text=/immortal/i")).toBeVisible();
});

test("secrets page lists declared backends", async ({ page }) => {
  await page.goto("/secrets");
  await expect(page.getByRole("heading", { name: /Secrets/i })).toBeVisible();
  // The default declaration set always includes a db role.
  await expect(page.locator("text=app-readonly").first()).toBeVisible();
});
