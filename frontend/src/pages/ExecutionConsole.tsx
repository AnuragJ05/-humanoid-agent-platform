import { useEffect, useMemo, useState } from "react";
import {
  Terminal, RefreshCcw, CheckCircle2, XCircle, Clock,
  FolderTree, Trash2, Search, Cpu,
} from "lucide-react";
import { api } from "../api/client";

type Run = {
  id: string;
  at: number;
  capability: string;
  args_summary: Record<string, unknown>;
  ok: boolean;
  duration_ms: number;
  detail: string;
  user_id: string;
  request_id: string;
  dry_run: boolean;
  output_preview: string;
  extra: Record<string, unknown>;
};

type Capability = {
  capability: string;
  aliases: string[];
  requires_ticket: boolean;
  handler: string;
};

type Workspace = {
  session_id: string;
  size_bytes: number;
  modified_at: number;
  path: string;
};

type TreeEntry = { path: string; type: "file" | "dir"; size_bytes: number };

export function ExecutionConsole() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [caps, setCaps] = useState<Capability[]>([]);
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "ok" | "failed">("all");
  const [selected, setSelected] = useState<Run | null>(null);
  const [tree, setTree] = useState<TreeEntry[] | null>(null);
  const [treeFor, setTreeFor] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const [r, c, w] = await Promise.all([
        api<{ runs: Run[] }>("/api/execution/runs?limit=200"),
        api<{ capabilities: Capability[] }>("/api/execution/capabilities"),
        api<{ workspaces: Workspace[] }>("/api/execution/workspaces"),
      ]);
      setRuns(r.runs);
      setCaps(c.capabilities);
      setWorkspaces(w.workspaces);
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setLoading(false);
    }
  }

  async function loadTree(sid: string) {
    setTreeFor(sid);
    try {
      const t = await api<{ tree: TreeEntry[] }>(`/api/execution/workspaces/${encodeURIComponent(sid)}/tree?limit=500`);
      setTree(t.tree);
    } catch (e: any) {
      setError(e.message ?? String(e));
    }
  }

  async function deleteWorkspace(sid: string) {
    if (!confirm(`Delete workspace ${sid}? This wipes the per-session sandbox.`)) return;
    try {
      await api(`/api/execution/workspaces/${encodeURIComponent(sid)}`, { method: "DELETE" });
      if (treeFor === sid) {
        setTree(null);
        setTreeFor(null);
      }
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    }
  }

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
  }, []);

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return runs.filter((r) => {
      if (statusFilter === "ok" && !r.ok) return false;
      if (statusFilter === "failed" && r.ok) return false;
      if (!q) return true;
      return [r.capability, r.detail, r.user_id, JSON.stringify(r.args_summary)]
        .some((v) => (v ?? "").toString().toLowerCase().includes(q));
    });
  }, [runs, filter, statusFilter]);

  const okCount = runs.filter((r) => r.ok).length;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <Terminal className="w-5 h-5 text-hap-purpleHi" /> Execution Console
          </h1>
          <p className="text-sm text-white/60">
            {runs.length} recent runs &middot;
            <span className="text-hap-success ml-1">{okCount} ok</span> &middot;
            <span className="text-red-300 ml-1">{runs.length - okCount} failed</span> &middot;
            {caps.length} capabilities &middot; {workspaces.length} workspace{workspaces.length === 1 ? "" : "s"}
          </p>
        </div>
        <button
          onClick={refresh}
          disabled={loading}
          className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50"
        >
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
        </button>
      </div>

      {error && <div className="text-sm text-hap-danger">{error}</div>}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="glass rounded-2xl p-4">
          <div className="text-xs uppercase tracking-wider text-white/50 mb-2 flex items-center gap-2">
            <Cpu className="w-3.5 h-3.5" /> Capabilities ({caps.length})
          </div>
          <div className="space-y-1.5 max-h-72 overflow-auto pr-1">
            {caps.map((c) => (
              <div key={c.capability} className="flex items-center justify-between text-xs">
                <span className="font-mono text-white/80">{c.capability}</span>
                <span className={`text-[9px] uppercase px-1.5 py-0.5 rounded border ${
                  c.requires_ticket
                    ? "bg-amber-500/15 border-amber-500/40 text-amber-300"
                    : "bg-hap-success/15 border-hap-success/40 text-hap-success"
                }`}>
                  {c.requires_ticket ? "ticket" : "read"}
                </span>
              </div>
            ))}
            {caps.length === 0 && <div className="text-xs text-white/40">No handlers registered.</div>}
          </div>
        </div>

        <div className="glass rounded-2xl p-4 lg:col-span-2">
          <div className="text-xs uppercase tracking-wider text-white/50 mb-2 flex items-center gap-2">
            <FolderTree className="w-3.5 h-3.5" /> Sandbox workspaces
          </div>
          <div className="space-y-1.5 max-h-72 overflow-auto pr-1">
            {workspaces.map((w) => (
              <div key={w.session_id} className="flex items-center justify-between text-xs">
                <div className="flex items-center gap-2 truncate">
                  <span className="font-mono text-white/80 truncate">{w.session_id}</span>
                  <span className="text-white/40">{(w.size_bytes / 1024).toFixed(1)} KB</span>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => loadTree(w.session_id)}
                    className="text-[10px] px-2 py-0.5 rounded bg-white/5 border border-white/10 hover:bg-white/10"
                  >
                    tree
                  </button>
                  <button
                    onClick={() => deleteWorkspace(w.session_id)}
                    className="text-[10px] px-2 py-0.5 rounded bg-red-500/10 border border-red-500/30 text-red-300 hover:bg-red-500/20"
                    title="Delete this workspace"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              </div>
            ))}
            {workspaces.length === 0 && (
              <div className="text-xs text-white/40">No workspaces yet \u2014 run something first.</div>
            )}
          </div>
          {tree && treeFor && (
            <div className="mt-3 border-t border-white/5 pt-2">
              <div className="text-[11px] text-white/50 mb-1">{treeFor} \u00b7 {tree.length} entries</div>
              <pre className="text-[11px] font-mono whitespace-pre bg-black/30 border border-white/10 rounded p-2 max-h-40 overflow-auto">
                {tree.map((t) => `${t.type === "dir" ? "[d]" : "   "} ${t.path}${t.type === "file" ? `  (${t.size_bytes}b)` : ""}`).join("\n")}
              </pre>
            </div>
          )}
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
                placeholder="Filter by capability, user, args\u2026"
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
                <th className="text-left py-2 pr-3">Capability</th>
                <th className="text-left py-2 pr-3">Status</th>
                <th className="text-left py-2 pr-3">Dur</th>
                <th className="text-left py-2 pr-3">Detail</th>
                <th className="text-left py-2 pr-3">User</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((r) => (
                <tr
                  key={r.id}
                  className="border-b border-white/5 hover:bg-white/5 cursor-pointer"
                  onClick={() => setSelected(r)}
                >
                  <td className="py-2 pr-3 text-white/60 whitespace-nowrap">{fmt(r.at)}</td>
                  <td className="py-2 pr-3 font-mono text-[11px]">
                    {r.capability}
                    {r.dry_run && <span className="ml-1 text-[9px] uppercase px-1 py-0.5 rounded bg-blue-500/15 border border-blue-500/40 text-blue-300">dry</span>}
                  </td>
                  <td className="py-2 pr-3">
                    {r.ok ? (
                      <span className="flex items-center gap-1 text-hap-success">
                        <CheckCircle2 className="w-3.5 h-3.5" /> ok
                      </span>
                    ) : (
                      <span className="flex items-center gap-1 text-red-300" title={r.detail}>
                        <XCircle className="w-3.5 h-3.5" /> fail
                      </span>
                    )}
                  </td>
                  <td className="py-2 pr-3 text-white/60">
                    <span className="flex items-center gap-1">
                      <Clock className="w-3 h-3" /> {r.duration_ms}ms
                    </span>
                  </td>
                  <td className="py-2 pr-3 text-white/70 max-w-md truncate" title={r.detail}>{r.detail}</td>
                  <td className="py-2 pr-3 font-mono text-[11px] text-white/60 truncate max-w-[8rem]" title={r.user_id}>{r.user_id}</td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-white/40">
                    No runs match the current filter.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {selected && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-6"
          onClick={() => setSelected(null)}
        >
          <div
            className="glass rounded-2xl p-5 max-w-3xl w-full max-h-[85vh] overflow-auto"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-2">
              <div className="font-mono text-sm">{selected.capability}</div>
              <button
                onClick={() => setSelected(null)}
                className="text-[11px] px-2 py-1 rounded bg-white/5 border border-white/10 hover:bg-white/10"
              >
                close
              </button>
            </div>
            <div className="text-xs text-white/60 mb-3">
              {fmt(selected.at)} \u00b7 {selected.ok ? "ok" : "fail"} \u00b7 {selected.duration_ms}ms \u00b7 {selected.user_id}
              {selected.dry_run && " \u00b7 dry-run"}
            </div>
            <div className="text-xs text-white/50 uppercase tracking-wider mb-1">Args</div>
            <pre className="text-[11px] font-mono whitespace-pre-wrap bg-black/30 border border-white/10 rounded p-2 mb-3">
              {JSON.stringify(selected.args_summary, null, 2)}
            </pre>
            <div className="text-xs text-white/50 uppercase tracking-wider mb-1">Detail</div>
            <pre className="text-[11px] font-mono whitespace-pre-wrap bg-black/30 border border-white/10 rounded p-2 mb-3">
              {selected.detail || "(none)"}
            </pre>
            {selected.output_preview && (
              <>
                <div className="text-xs text-white/50 uppercase tracking-wider mb-1">Output preview</div>
                <pre className="text-[11px] font-mono whitespace-pre-wrap bg-black/30 border border-white/10 rounded p-2">
                  {selected.output_preview}
                </pre>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function fmt(seconds: number): string {
  try {
    return new Date(seconds * 1000).toLocaleString();
  } catch {
    return String(seconds);
  }
}
