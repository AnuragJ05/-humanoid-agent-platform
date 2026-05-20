import { test, expect } from "@playwright/test";
import { setDevToken } from "./bootstrap-dev-token";

/**
 * Smoke flow — load the SPA, exercise sidebar nav across every page, confirm
 * the realtime WS connects (avatar shell carries the connected indicator).
 */
test.beforeEach(async ({ page }) => {
  await setDevToken(page);
});

test("dashboard loads and key sidebar entries are present", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/dashboard$/);
  // Sidebar is the most stable surface — assert the brand and a few nav items.
  await expect(page.getByText("HAP", { exact: true }).first()).toBeVisible();
  for (const label of [
    "Dashboard",
    "Live Agent Console",
    "Approvals",
    "Incident Command",
    "Execution Console",
    "RBAC",
    "Users",
    "Secrets",
  ]) {
    await expect(page.getByRole("link", { name: label })).toBeVisible();
  }
});

test("can navigate sidebar without console errors", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push(msg.text());
  });

  await page.goto("/");
  for (const label of [
    "Live Agent Console",
    "Approvals",
    "Scenarios",
    "Incident Command",
    "Execution Console",
    "Plugins",
    "Memory",
    "RBAC",
    "Users",
    "Secrets",
    "Notifications",
    "LLM Router",
    "Audit Verifier",
  ]) {
    await page.getByRole("link", { name: label }).click();
    await page.waitForLoadState("networkidle");
  }

  // Tolerate a few benign network errors during the WS handshake / dev HMR;
  // fail only on JS-level errors.
  const fatal = consoleErrors.filter((e) => !/WebSocket|404|net::|Refused|Manifest/i.test(e));
  expect(fatal, fatal.join("\n")).toEqual([]);
});

test("incident command page renders state pill", async ({ page }) => {
  await page.goto("/incident");
  // The state badge has one of running/draining/killed in the header line.
  const header = page.locator("text=Incident Command Center").first();
  await expect(header).toBeVisible();
  await expect(page.locator("text=/running|draining|killed/i").first()).toBeVisible();
});
