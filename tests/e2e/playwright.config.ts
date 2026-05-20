import { defineConfig, devices } from "@playwright/test";

const FRONTEND = process.env.HAP_E2E_FRONTEND_URL ?? "http://localhost:8080";

/**
 * The compose stack must already be up. We use the dev token shortcut so the
 * tests don't depend on a real Keycloak realm — see `bootstrap-dev-token.ts`.
 */
export default defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["github"], ["list"]] : "list",
  fullyParallel: false,
  use: {
    baseURL: FRONTEND,
    trace: "retain-on-failure",
    video: "retain-on-failure",
    screenshot: "only-on-failure",
    actionTimeout: 8_000,
    navigationTimeout: 15_000,
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"] },
    },
  ],
});
