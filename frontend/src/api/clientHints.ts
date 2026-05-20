/** Bits about the operator's browser / OS for planner context (server cannot reach their disk). */

export type ClientHintsPayload = {
  os: string;
  shell_hint?: string;
  user_agent?: string;
};

export function getClientHints(): ClientHintsPayload {
  if (typeof navigator === "undefined") {
    return { os: "unknown" };
  }
  const ua = navigator.userAgent || "";
  let os = "unknown";
  if (/Windows/i.test(ua)) os = "Windows";
  else if (/Mac OS X|Macintosh/i.test(ua)) os = "macOS";
  else if (/Linux/i.test(ua) && !/Android/i.test(ua)) os = "Linux";
  else if (/Android/i.test(ua)) os = "Android";
  else if (/iPhone|iPad|iPod/i.test(ua)) os = "iOS";

  const shell_hint =
    os === "Windows" ? "powershell" : os === "macOS" ? "posix" : "posix";

  return {
    os,
    shell_hint,
    user_agent: ua.length > 500 ? `${ua.slice(0, 500)}…` : ua,
  };
}
