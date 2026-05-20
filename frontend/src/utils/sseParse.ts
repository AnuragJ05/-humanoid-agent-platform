/** Normalize CRLF so SSE blank-line framing splits reliably (proxies / Windows). */
export function normalizeSseNewlines(chunk: string): string {
  return chunk.replace(/\r\n/g, "\n");
}

/** Split buffered SSE by blank line; `rest` may be an incomplete trailing event. */
export function splitSseEvents(buf: string): { events: string[]; rest: string } {
  const parts = buf.split("\n\n");
  const rest = parts.pop() ?? "";
  return { events: parts, rest };
}

export function parseSseDataJson(block: string): Record<string, unknown> | null {
  const dataLine = block.split("\n").find((l) => l.startsWith("data:"));
  if (!dataLine) return null;
  try {
    return JSON.parse(dataLine.slice(5).trim()) as Record<string, unknown>;
  } catch {
    return null;
  }
}
