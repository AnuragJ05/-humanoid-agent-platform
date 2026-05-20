const _env = (import.meta as any).env || {};
/** Same-origin API (e.g. Semicolons single-container: nginx on :8000 proxies `/api`). */
const BASE =
  _env.VITE_USE_RELATIVE_API === "1" || _env.VITE_USE_RELATIVE_API === "true"
    ? ""
    : _env.VITE_API_BASE_URL || "http://localhost:8000";

const TOKEN_KEY = "hap.dev.token";
const DEFAULT_TOKEN = "dev.alice.admin";

export function getToken(): string {
  try {
    return localStorage.getItem(TOKEN_KEY) || DEFAULT_TOKEN;
  } catch {
    return DEFAULT_TOKEN;
  }
}

export function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    /* ignore */
  }
  // Reload so all WS/HTTP clients pick up the new identity.
  window.location.reload();
}

function authHeaders(): Record<string, string> {
  return { Authorization: `Bearer ${getToken()}` };
}

export async function api<T = unknown>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(),
      ...(init.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json() as Record<string, unknown>;
      detail =
        (typeof body.detail === "string" && body.detail) ||
        (typeof body.message === "string" && body.message) ||
        (body.error === "kill_switch_active" &&
          typeof body.message === "string" &&
          body.message) ||
        detail;
      if (body.error === "kill_switch_active" && typeof body.state === "string") {
        detail = `${detail} (incident state: ${body.state})`;
      }
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const apiBase = BASE;
