/** WebSocket origin for API gateway (realtime, voice).
 *
 * Order:
 * 1. `VITE_WS_BASE_URL` when set.
 * 2. `VITE_USE_RELATIVE_API` — same host/port as the page (Semicolons single-container on :8000).
 * 3. Same host as `VITE_API_BASE_URL` when set (keeps WS aligned with HTTP).
 * 4. `window.location` hostname + port **8000** (split compose: UI on 8080, gateway on 8000).
 */
export function getWsBase(): string {
  const meta = import.meta as unknown as {
    env?: {
      VITE_WS_BASE_URL?: string;
      VITE_API_BASE_URL?: string;
      VITE_USE_RELATIVE_API?: string;
    };
  };
  const wsEnv = meta.env?.VITE_WS_BASE_URL;
  if (wsEnv?.trim()) return wsEnv.replace(/\/$/, "");
  if (meta.env?.VITE_USE_RELATIVE_API === "1" || meta.env?.VITE_USE_RELATIVE_API === "true") {
    if (typeof window !== "undefined") {
      const { protocol, host } = window.location;
      const wsProto = protocol === "https:" ? "wss:" : "ws:";
      return `${wsProto}//${host}`;
    }
  }
  const apiBase = meta.env?.VITE_API_BASE_URL?.trim();
  if (apiBase) {
    try {
      const u = new URL(apiBase);
      const wsProto = u.protocol === "https:" ? "wss:" : "ws:";
      return `${wsProto}//${u.host}`;
    } catch {
      /* fall through */
    }
  }
  if (typeof window !== "undefined") {
    const { protocol, hostname } = window.location;
    const wsProto = protocol === "https:" ? "wss:" : "ws:";
    return `${wsProto}//${hostname}:8000`;
  }
  return "ws://localhost:8000";
}
