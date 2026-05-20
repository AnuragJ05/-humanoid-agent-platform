import { Page } from "@playwright/test";

/**
 * The frontend's `api/client.ts` reads `localStorage.hap.dev.token` on every
 * call and falls back to `dev.alice.admin`. We seed an explicit value before
 * loading the SPA so every test starts with a known identity.
 */
export const DEV_TOKEN = process.env.HAP_E2E_DEV_TOKEN ?? "dev.alice.admin";

export async function setDevToken(page: Page, token: string = DEV_TOKEN) {
  await page.addInitScript((tok) => {
    try {
      window.localStorage.setItem("hap.dev.token", tok);
    } catch {
      /* no-op */
    }
  }, token);
}
