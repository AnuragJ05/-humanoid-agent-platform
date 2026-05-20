import { useEffect, useRef, useState } from "react";
import {
  Cpu, RefreshCcw, DollarSign, Timer, AlertTriangle,
  Zap, Database, Activity, Sparkles, Trash2,
} from "lucide-react";
import { api, apiBase, getToken } from "../api/client";
import { normalizeSseNewlines, parseSseDataJson, splitSseEvents } from "../utils/sseParse";

type ProviderStats = {
  calls: number;
  ok: number;
  errors: number;
  p50_ms: number;
  p95_ms: number;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
};

type CacheStats = {
  backend: string;
  hits: number;
  misses: number;
  sets: number;
  hit_rate: number;
};

type HealthEntry = {
  state: "ok" | "degraded" | "down";
  last_checked_at: number;
  last_latency_ms: number | null;
  last_error: string | null;
  consecutive_ok: number;
  consecutive_fail: number;
};

type LLMResponse = {
  chain: string[];
  primary: string;
  strategy: string;
  stats: Record<string, ProviderStats>;
  cache: CacheStats;
  health: Record<string, HealthEntry>;
};

const STRATEGIES = ["fallback", "cheapest", "fastest", "round_robin"] as const;
type Strategy = (typeof STRATEGIES)[number];

const HEALTH_BADGE: Record<HealthEntry["state"], string> = {
  ok:       "bg-hap-success/15 border-hap-success/40 text-hap-success",
  degraded: "bg-amber-500/15 border-amber-500/40 text-amber-300",
  down:     "bg-red-500/15 border-red-500/40 text-red-300",
};

export function LLMDashboard() {
  const [data, setData] = useState<LLMResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Streaming playground state.
  const [playgroundPrompt, setPlaygroundPrompt] = useState(
    "Plan a safe rollout of payments-svc v1.4 to the staging cluster.",
  );
  const [playgroundOut, setPlaygroundOut] = useState("");
  const [streaming, setStreaming] = useState(false);
  const streamAbortRef = useRef<AbortController | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const r = await api<LLMResponse>("/api/agent/admin/llm");
      setData(r);
    } catch (e: any) { setError(e.message); }
    finally { setLoading(false); }
  }

  async function setStrategy(s: Strategy) {
    try {
      await api("/api/agent/admin/llm/strategy", {
        method: "POST",
        body: JSON.stringify({ strategy: s }),
      });
      refresh();
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function clearCache() {
    try {
      await api("/api/agent/admin/llm/cache/clear", { method: "POST" });
      refresh();
    } catch (e: any) {
      setError(e.message);
    }
  }

  async function runStream() {
    if (streaming) {
      streamAbortRef.current?.abort();
      streamAbortRef.current = null;
      setStreaming(false);
      return;
    }
    setPlaygroundOut("");
    setStreaming(true);
    const ctrl = new AbortController();
    streamAbortRef.current = ctrl;
    try {
      const resp = await fetch(`${apiBase}/api/agent/llm/stream`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${getToken()}`,
          Accept: "text/event-stream",
        },
        body: JSON.stringify({
          messages: [
            { role: "system", content: "You are a senior platform engineer. Be terse." },
            { role: "user", content: playgroundPrompt },
          ],
          chat_live_hints: true,
        }),
        signal: ctrl.signal,
      });
      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}`);
      }
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (value) {
          buf = normalizeSseNewlines(buf + decoder.decode(value, { stream: true }));
          const { events, rest } = splitSseEvents(buf);
          buf = rest;
          for (const ev of events) {
            const payload = parseSseDataJson(ev);
            if (!payload) continue;
            if (payload.kind === "text" && typeof payload.text === "string") {
              setPlaygroundOut((cur) => cur + payload.text);
            } else if (payload.kind === "stop") {
              // Stream ended.
            } else if (payload.detail) {
              setPlaygroundOut((cur) => cur + `\n[error] ${payload.detail}`);
            }
          }
        }
        if (done) break;
      }
      if (buf.trim()) {
        const tail = parseSseDataJson(buf);
        if (tail) {
          if (tail.kind === "text" && typeof tail.text === "string") {
            setPlaygroundOut((cur) => cur + tail.text);
          } else if (tail.detail) {
            setPlaygroundOut((cur) => cur + `\n[error] ${tail.detail}`);
          }
        }
      }
    } catch (e: any) {
      if (e.name !== "AbortError") {
        setPlaygroundOut((cur) => cur + `\n[failed] ${e.message ?? e}`);
      }
    } finally {
      setStreaming(false);
      streamAbortRef.current = null;
      refresh();
    }
  }

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, []);

  const totalCalls = data ? Object.values(data.stats).reduce((a, s) => a + s.calls, 0) : 0;
  const totalCost = data ? Object.values(data.stats).reduce((a, s) => a + s.cost_usd, 0) : 0;

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <Cpu className="w-5 h-5" /> LLM Router
          </h1>
          <p className="text-sm text-white/60">
            Live cost &amp; latency per provider &middot; strategy
            {data && <span className="ml-1 text-white/80">{data.strategy}</span>} &middot; cache
            {data && <span className="ml-1 text-white/80">{data.cache.backend} ({(data.cache.hit_rate * 100).toFixed(1)}% hit)</span>}
          </p>
        </div>
        <button onClick={refresh} disabled={loading} className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50">
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>

      {error && <div className="text-sm text-hap-danger">{error}</div>}

      {data && (
        <>
          <div className="glass rounded-2xl p-4">
            <div className="flex items-center justify-between mb-2">
              <div className="text-sm text-white/60">Provider chain (primary &rarr; fallbacks)</div>
              <div className="flex items-center gap-1 text-[11px]">
                {STRATEGIES.map((s) => (
                  <button
                    key={s}
                    onClick={() => setStrategy(s)}
                    className={`px-2 py-1 rounded border ${
                      data.strategy === s
                        ? "bg-hap-purple/30 border-hap-purple/60 text-white"
                        : "bg-white/5 border-white/10 text-white/60 hover:text-white"
                    }`}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {data.chain.map((p, i) => {
                const h = data.health[p];
                return (
                  <div key={p} className="flex items-center gap-2">
                    <div className="flex flex-col items-start gap-0.5 max-w-[20rem]">
                      <span className={`px-3 py-1.5 rounded-lg text-sm border flex items-center gap-2 ${
                        i === 0 ? "bg-hap-mint/10 border-hap-mint/40 text-hap-mint" : "bg-white/5 border-white/10 text-white/70"
                      }`}>
                        {i === 0 && "\u2605 "}{p}
                        {h && (
                          <span className={`text-[9px] uppercase px-1.5 py-0.5 rounded border ${HEALTH_BADGE[h.state]}`}>
                            {h.state}
                          </span>
                        )}
                      </span>
                      {h?.last_error ? (
                        <span className="text-[10px] text-red-300/90 leading-snug break-words" title={h.last_error}>
                          {h.last_error}
                        </span>
                      ) : null}
                    </div>
                    {i < data.chain.length - 1 && <span className="text-white/40">&rarr;</span>}
                  </div>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Stat label="Total LLM calls"  value={totalCalls.toLocaleString()} Icon={Cpu} />
            <Stat label="Total est. cost"  value={`$${totalCost.toFixed(4)}`}  Icon={DollarSign} />
            <Stat label="Cache hit rate"   value={`${(data.cache.hit_rate * 100).toFixed(1)}%`} Icon={Database} />
            <Stat label="Active provider"  value={data.primary} Icon={Timer} />
          </div>

          <div className="glass rounded-2xl p-5 overflow-auto">
            <div className="font-medium mb-3 flex items-center justify-between">
              <span>Per-provider stats</span>
              <button
                onClick={clearCache}
                className="flex items-center gap-1 text-[11px] px-2 py-1 rounded bg-white/5 border border-white/10 hover:bg-white/10"
              >
                <Trash2 className="w-3 h-3" /> Clear cache
              </button>
            </div>
            <table className="w-full text-xs">
              <thead className="text-white/50">
                <tr className="border-b border-white/5">
                  <th className="text-left py-1.5 pr-3">provider</th>
                  <th>health</th>
                  <th>calls</th>
                  <th>ok</th>
                  <th>err</th>
                  <th>p50 ms</th>
                  <th>p95 ms</th>
                  <th>in tok</th>
                  <th>out tok</th>
                  <th>cost USD</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.stats).length === 0 && (
                  <tr><td colSpan={10} className="py-3 text-white/50 italic">
                    No LLM calls yet. Run a scenario, submit a goal, or use the playground below.
                  </td></tr>
                )}
                {Object.entries(data.stats).map(([prov, s]) => {
                  const h = data.health[prov];
                  return (
                    <tr key={prov} className="border-b border-white/5">
                      <td className="py-1.5 pr-3 font-mono">{prov}</td>
                      <td className="text-center">
                        {h ? (
                          <span className={`text-[9px] uppercase px-1.5 py-0.5 rounded border ${HEALTH_BADGE[h.state]}`}>
                            {h.state}
                          </span>
                        ) : "?"}
                      </td>
                      <td className="text-center">{s.calls}</td>
                      <td className="text-center text-hap-success">{s.ok}</td>
                      <td className="text-center">
                        {s.errors > 0 ? (
                          <span className="text-hap-danger flex items-center justify-center gap-1">
                            <AlertTriangle className="w-3 h-3" /> {s.errors}
                          </span>
                        ) : "0"}
                      </td>
                      <td className="text-center">{s.p50_ms}</td>
                      <td className="text-center">{s.p95_ms}</td>
                      <td className="text-center">{s.tokens_in.toLocaleString()}</td>
                      <td className="text-center">{s.tokens_out.toLocaleString()}</td>
                      <td className="text-right font-mono">${s.cost_usd.toFixed(6)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <div className="mt-3 text-[11px] text-white/40">
              Costs are estimates from configured rate cards. Tweak via <code className="font-mono">HAP_COST_OPENAI</code>, <code className="font-mono">HAP_COST_ANTHROPIC</code>, etc.
            </div>
          </div>

          <div className="glass rounded-2xl p-5">
            <div className="font-medium mb-2 flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-hap-purpleHi" /> Streaming playground
              <span className="text-[10px] text-white/40 ml-1">
                <Activity className="inline w-3 h-3 mr-1" />
                Calls <code className="font-mono">/api/agent/llm/stream</code> via SSE
              </span>
            </div>
            <textarea
              value={playgroundPrompt}
              onChange={(e) => setPlaygroundPrompt(e.target.value)}
              rows={3}
              className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
            />
            <p className="mt-1.5 text-[10px] text-white/45 leading-relaxed">
              Live read-only hints are on (Docker lists, GitHub repo list, GitHub repo README/tree for architecture
              questions with <code className="font-mono">owner/repo</code> or a github.com URL, desktop bridge status).
            </p>
            <div className="flex items-center gap-2 mt-2">
              <button
                onClick={runStream}
                className={`flex items-center gap-2 text-xs px-3 py-2 rounded-lg border ${
                  streaming
                    ? "bg-red-500/15 border-red-500/40 text-red-300"
                    : "bg-hap-purple/30 border-hap-purple/60 hover:bg-hap-purple/40"
                }`}
              >
                <Zap className="w-3.5 h-3.5" />
                {streaming ? "Stop" : "Stream"}
              </button>
              <span className="text-[10px] text-white/40">
                {playgroundOut.length} chars streamed
              </span>
            </div>
            <pre className="mt-3 text-xs whitespace-pre-wrap break-words bg-black/30 border border-white/10 rounded-lg p-3 min-h-[120px] max-h-[260px] overflow-auto font-mono">
              {playgroundOut || (streaming ? "Connecting\u2026" : "Click Stream to call the router.")}
            </pre>
          </div>
        </>
      )}
    </div>
  );
}

function Stat({ label, value, Icon }: { label: string; value: any; Icon: any }) {
  return (
    <div className="glass rounded-2xl p-4">
      <div className="flex items-center gap-2 text-white/60 text-xs">
        <Icon className="w-3.5 h-3.5" /> {label}
      </div>
      <div className="text-2xl font-semibold mt-1">{value}</div>
    </div>
  );
}
