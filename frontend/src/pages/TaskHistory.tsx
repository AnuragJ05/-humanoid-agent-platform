import { useEffect, useState } from "react";
import { RefreshCcw } from "lucide-react";
import { api } from "../api/client";

type TaskRow = {
  id: string;
  title: string;
  goal: string;
  status: string;
  created_at: string | null;
  session_id: string;
};

function formatRelative(iso: string | null): string {
  if (!iso) return "—";
  const then = new Date(iso).getTime();
  const sec = Math.floor((Date.now() - then) / 1000);
  if (sec < 5) return "just now";
  if (sec < 60) return `${sec}s ago`;
  const min = Math.floor(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const d = Math.floor(hr / 24);
  return `${d}d ago`;
}

const badge = (s: string) =>
  s === "succeeded" || s === "completed"
    ? "bg-hap-success/15 text-hap-success border-hap-success/40"
    : s === "failed"
      ? "bg-hap-danger/15  text-hap-danger  border-hap-danger/40"
      : s === "awaiting_approval" || s === "pending"
        ? "bg-hap-warning/15 text-hap-warning border-hap-warning/40"
        : "bg-white/10 text-white/70 border-white/20";

export function TaskHistory() {
  const [rows, setRows] = useState<TaskRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const r = await api<{ tasks: TaskRow[] }>("/api/agent/tasks?limit=50");
      setRows(r.tasks || []);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "failed to load tasks");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  return (
    <div className="glass rounded-2xl p-5">
      <div className="flex items-center justify-between mb-3">
        <div className="font-medium">Task History</div>
        <button
          type="button"
          onClick={() => void refresh()}
          disabled={loading}
          className="flex items-center gap-1.5 text-xs px-2 py-1 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50"
        >
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && <div className="text-sm text-hap-danger mb-2">{error}</div>}

      {!loading && rows.length === 0 && !error && (
        <div className="text-sm text-white/50 py-6 text-center">
          No tasks yet. Run a scenario from Scenarios or submit a goal in the Live Agent Console.
        </div>
      )}

      {(rows.length > 0 || loading) && (
        <table className="w-full text-sm">
          <thead className="text-left text-white/50 text-xs uppercase tracking-wider">
            <tr>
              <th className="py-2">ID</th>
              <th>Title</th>
              <th>Goal</th>
              <th>Status</th>
              <th>When</th>
            </tr>
          </thead>
          <tbody>
            {loading && rows.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-6 text-white/40 text-center">
                  Loading…
                </td>
              </tr>
            ) : (
              rows.map((r) => (
                <tr key={r.id} className="border-t border-white/5">
                  <td className="py-2 font-mono text-xs text-white/60">{r.id.slice(0, 8)}…</td>
                  <td>{r.title}</td>
                  <td className="text-white/60 max-w-[220px] truncate" title={r.goal}>
                    {r.goal}
                  </td>
                  <td>
                    <span className={`text-[11px] px-2 py-0.5 rounded border ${badge(r.status)}`}>{r.status}</span>
                  </td>
                  <td className="text-white/50 text-xs">{formatRelative(r.created_at)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      )}
    </div>
  );
}
