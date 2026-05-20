import { useEffect, useMemo, useState } from "react";
import { Bell, RefreshCcw, Send, Search, CheckCircle2, XCircle, AlertCircle } from "lucide-react";
import { api } from "../api/client";

type Severity = "info" | "warning" | "critical";

type Delivery = {
  id: string;
  at: string;
  channel: string;
  target: string;
  event: string;
  severity: Severity;
  subject: string;
  ok: boolean;
  detail: string;
  attempts: number;
  request_id?: string | null;
  extra?: Record<string, unknown>;
};

type ChannelInfo = { name: string; live: boolean };

const SEVERITY_BADGE: Record<Severity, string> = {
  info: "bg-blue-500/15 border-blue-500/40 text-blue-300",
  warning: "bg-amber-500/15 border-amber-500/40 text-amber-300",
  critical: "bg-red-500/15 border-red-500/40 text-red-300",
};

export function Notifications() {
  const [deliveries, setDeliveries] = useState<Delivery[]>([]);
  const [channels, setChannels] = useState<ChannelInfo[]>([]);
  const [events, setEvents] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "ok" | "failed">("all");

  // Send-test form state
  const [testEvent, setTestEvent] = useState("alert.critical");
  const [testSeverity, setTestSeverity] = useState<Severity>("critical");
  const [testSubject, setTestSubject] = useState("HumynX test alert");
  const [testMessage, setTestMessage] = useState("This is a test notification from the UI.");
  const [sending, setSending] = useState(false);
  const [sendResult, setSendResult] = useState<string>("");

  async function refresh() {
    setLoading(true);
    try {
      const [dRes, cRes, eRes] = await Promise.all([
        api<{ deliveries: Delivery[] }>("/api/notify/deliveries?limit=200"),
        api<{ channels: ChannelInfo[] }>("/api/notify/channels"),
        api<{ events: string[] }>("/api/notify/events"),
      ]);
      setDeliveries(dRes.deliveries);
      setChannels(cRes.channels);
      setEvents(eRes.events);
    } catch (e: any) {
      setSendResult(`refresh failed: ${e.message ?? e}`);
    } finally {
      setLoading(false);
    }
  }

  async function sendTest() {
    setSending(true);
    setSendResult("");
    try {
      const r = await api<{ status: string; deliveries: Array<{ channel: string; ok: boolean }> }>(
        "/api/notify/notify/event",
        {
          method: "POST",
          body: JSON.stringify({
            event: testEvent,
            severity: testSeverity,
            context: {
              subject: testSubject,
              message: testMessage,
              source: "ui-test",
            },
          }),
        },
      );
      const okCount = r.deliveries.filter((d) => d.ok).length;
      setSendResult(`${r.status} \u2014 ${okCount}/${r.deliveries.length} channels delivered`);
      refresh();
    } catch (e: any) {
      setSendResult(`failed: ${e.message ?? e}`);
    } finally {
      setSending(false);
    }
  }

  useEffect(() => {
    refresh();
    const t = window.setInterval(refresh, 7000);
    return () => window.clearInterval(t);
  }, []);

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return deliveries.filter((d) => {
      if (statusFilter === "ok" && !d.ok) return false;
      if (statusFilter === "failed" && d.ok) return false;
      if (!q) return true;
      return [d.channel, d.event, d.subject, d.target, d.detail]
        .some((v) => v?.toLowerCase().includes(q));
    });
  }, [deliveries, filter, statusFilter]);

  const okCount = deliveries.filter((d) => d.ok).length;
  const failCount = deliveries.length - okCount;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <Bell className="w-5 h-5 text-hap-purpleHi" /> Notifications
          </h1>
          <p className="text-sm text-white/60">
            {deliveries.length} recent deliveries &middot;
            <span className="text-hap-success ml-1">{okCount} ok</span> &middot;
            <span className="text-red-300 ml-1">{failCount} failed</span>
          </p>
        </div>
        <button
          onClick={refresh}
          disabled={loading}
          className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50"
        >
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="glass rounded-2xl p-4">
          <div className="text-xs uppercase tracking-wider text-white/50 mb-2">Channels</div>
          <div className="space-y-1.5">
            {channels.map((c) => (
              <div key={c.name} className="flex items-center justify-between text-sm">
                <span className="capitalize">{c.name}</span>
                {c.live ? (
                  <span className="text-[10px] px-2 py-0.5 rounded bg-hap-success/15 border border-hap-success/40 text-hap-success">
                    live
                  </span>
                ) : (
                  <span className="text-[10px] px-2 py-0.5 rounded bg-white/5 border border-white/10 text-white/50">
                    mock
                  </span>
                )}
              </div>
            ))}
            {channels.length === 0 && <div className="text-xs text-white/40">No channels.</div>}
          </div>
        </div>

        <div className="glass rounded-2xl p-4 lg:col-span-2">
          <div className="text-xs uppercase tracking-wider text-white/50 mb-2 flex items-center gap-2">
            <Send className="w-3.5 h-3.5" /> Send a test notification
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <select
              value={testEvent}
              onChange={(e) => setTestEvent(e.target.value)}
              className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
            >
              {events.map((ev) => <option key={ev} value={ev}>{ev}</option>)}
              {events.indexOf(testEvent) < 0 && <option value={testEvent}>{testEvent}</option>}
            </select>
            <select
              value={testSeverity}
              onChange={(e) => setTestSeverity(e.target.value as Severity)}
              className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
            >
              <option value="info">info</option>
              <option value="warning">warning</option>
              <option value="critical">critical</option>
            </select>
            <input
              value={testSubject}
              onChange={(e) => setTestSubject(e.target.value)}
              placeholder="Subject"
              className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 sm:col-span-2"
            />
            <textarea
              value={testMessage}
              onChange={(e) => setTestMessage(e.target.value)}
              rows={2}
              className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 sm:col-span-2"
            />
          </div>
          <div className="flex items-center gap-3 mt-3">
            <button
              onClick={sendTest}
              disabled={sending}
              className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40 disabled:opacity-50"
            >
              <Send className="w-3.5 h-3.5" />
              {sending ? "Sending\u2026" : "Send"}
            </button>
            {sendResult && <div className="text-xs text-white/60">{sendResult}</div>}
          </div>
        </div>
      </div>

      <div className="glass rounded-2xl p-4">
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-white/40" />
              <input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Filter by channel, event, subject, target\u2026"
                className="text-xs pl-7 pr-3 py-2 rounded-lg bg-white/5 border border-white/10 outline-none focus:border-hap-purpleHi/60 w-72"
              />
            </div>
            <div className="flex items-center gap-1 text-[11px]">
              {(["all", "ok", "failed"] as const).map((opt) => (
                <button
                  key={opt}
                  onClick={() => setStatusFilter(opt)}
                  className={`px-2 py-1 rounded border ${
                    statusFilter === opt
                      ? "bg-hap-purple/30 border-hap-purple/60 text-white"
                      : "bg-white/5 border-white/10 text-white/60 hover:text-white"
                  }`}
                >
                  {opt}
                </button>
              ))}
            </div>
          </div>
          <div className="text-xs text-white/40">{filtered.length} shown</div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-white/50 uppercase tracking-wider">
              <tr className="border-b border-white/10">
                <th className="text-left py-2 pr-3">When</th>
                <th className="text-left py-2 pr-3">Channel</th>
                <th className="text-left py-2 pr-3">Event</th>
                <th className="text-left py-2 pr-3">Severity</th>
                <th className="text-left py-2 pr-3">Subject</th>
                <th className="text-left py-2 pr-3">Target</th>
                <th className="text-left py-2 pr-3">Status</th>
                <th className="text-left py-2 pr-3">Tries</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((d) => (
                <tr key={d.id} className="border-b border-white/5 hover:bg-white/5">
                  <td className="py-2 pr-3 text-white/60 whitespace-nowrap">{fmt(d.at)}</td>
                  <td className="py-2 pr-3">
                    <span className="px-2 py-0.5 rounded border border-white/10 bg-white/5 capitalize">
                      {d.channel}
                    </span>
                  </td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-white/70">{d.event}</td>
                  <td className="py-2 pr-3">
                    <span className={`text-[10px] px-2 py-0.5 rounded border ${SEVERITY_BADGE[d.severity]}`}>
                      {d.severity}
                    </span>
                  </td>
                  <td className="py-2 pr-3 max-w-xs truncate" title={d.subject}>{d.subject}</td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-white/60 max-w-[10rem] truncate" title={d.target}>
                    {d.target}
                  </td>
                  <td className="py-2 pr-3">
                    {d.ok ? (
                      <span className="flex items-center gap-1 text-hap-success">
                        <CheckCircle2 className="w-3.5 h-3.5" /> ok
                      </span>
                    ) : (
                      <span className="flex items-center gap-1 text-red-300" title={d.detail}>
                        <XCircle className="w-3.5 h-3.5" /> fail
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-white/60">
                    {d.attempts > 1 ? (
                      <span className="flex items-center gap-1 text-amber-300">
                        <AlertCircle className="w-3 h-3" /> {d.attempts}
                      </span>
                    ) : (
                      d.attempts
                    )}
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={8} className="py-6 text-center text-white/40">
                    No deliveries match the current filter.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function fmt(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleString();
  } catch {
    return iso;
  }
}
