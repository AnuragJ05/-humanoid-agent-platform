import { test, expect } from "@playwright/test";
import { setDevToken } from "./bootstrap-dev-token";

/**
 * Operator flow — open Incident Command, drain the fleet, see the state pill
 * flip, then resume and confirm we're back to running.
 */
test.beforeEach(async ({ page }) => {
  await setDevToken(page);
});

test("drain → resume cycle", async ({ page }) => {
  await page.goto("/incident");

  // Make sure we start from running. The Resume button is disabled when the
  // state is running, so we wait for the Drain button to be enabled instead.
  const drainBtn = page.getByRole("button", { name: /^Drain$/i });
  const resumeBtn = page.getByRole("button", { name: /^Resume$/i });

  await expect(drainBtn).toBeEnabled();

  await page.getByPlaceholder(/Reason/i).fill("playwright drain");
  await drainBtn.click();

  await expect(page.locator("text=/draining/i").first()).toBeVisible();
  await expect(resumeBtn).toBeEnabled();

  await resumeBtn.click();
  await expect(page.locator("text=/running/i").first()).toBeVisible();
  await expect(drainBtn).toBeEnabled();
});
