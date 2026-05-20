import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Vault, RefreshCcw, Plus, Trash2, Key, Server, Database,
  Eye, EyeOff, AlertTriangle, Search, X,
} from "lucide-react";
import { api } from "../api/client";

type Backend = {
  family: "db" | "aws" | "kv";
  role: string;
  description: string;
  requires_perm: string;
};

type Lease = {
  lease_id: string;
  backend: string;
  role: string;
  tenant_id: string;
  actor_user_id: string;
  ttl_seconds: number;
  issued_at: number;
  expires_at: number;
  live: boolean;
  data?: Record<string, any>;
};

const FAMILY_BADGE: Record<string, string> = {
  db: "bg-blue-500/15 border-blue-500/40 text-blue-300",
  aws: "bg-amber-500/15 border-amber-500/40 text-amber-300",
  kv: "bg-hap-purple/15 border-hap-purple/40 text-hap-purpleHi",
};

const FAMILY_ICON: Record<string, typeof Database> = {
  db: Database,
  aws: Server,
  kv: Key,
};

export function Secrets() {
  const [backends, setBackends] = useState<Backend[]>([]);
  const [leases, setLeases] = useState<Lease[]>([]);
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [includeExpired, setIncludeExpired] = useState(false);
  const [filter, setFilter] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  // Issue form
  const [showIssue, setShowIssue] = useState(false);
  const [issueFamily, setIssueFamily] = useState<Backend["family"]>("db");
  const [issueRole, setIssueRole] = useState("app-readonly");
  const [issueTtl, setIssueTtl] = useState<number | "">(900);
  const [issueResult, setIssueResult] = useState<Lease | null>(null);
  const [showSecret, setShowSecret] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [b, l] = await Promise.all([
        api<{ backends: Backend[] }>("/api/auth/secrets/backends"),
        api<{ leases: Lease[]; ledger_backend: string }>(
          `/api/auth/secrets/leases?${scope === "all" ? "all=1" : ""}${
            includeExpired ? "&include_expired=1" : ""
          }`,
        ),
      ]);
      setBackends(b.backends);
      setLeases(l.leases);
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setLoading(false);
    }
  }, [scope, includeExpired]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function issue() {
    setBusy("issue");
    setError(null);
    try {
      const r = await api<Lease>("/api/auth/secrets/lease", {
        method: "POST",
        body: JSON.stringify({
          family: issueFamily,
          role: issueRole.trim(),
          ttl_seconds: issueTtl === "" ? null : issueTtl,
        }),
      });
      setIssueResult(r);
      setShowSecret(true);
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setBusy(null);
    }
  }

  async function revoke(lease_id: string) {
    if (!confirm(`Revoke lease ${lease_id}?`)) return;
    setBusy(lease_id);
    try {
      await api(`/api/auth/secrets/leases/${encodeURIComponent(lease_id)}`, { method: "DELETE" });
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setBusy(null);
    }
  }

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return leases;
    return leases.filter((l) =>
      [l.lease_id, l.backend, l.role, l.actor_user_id]
        .some((v) => (v ?? "").toString().toLowerCase().includes(q)),
    );
  }, [leases, filter]);

  // Auto-pick a sensible default role when family changes
  useEffect(() => {
    const first = backends.find((b) => b.family === issueFamily);
    if (first) setIssueRole(first.role);
  }, [issueFamily, backends]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <Vault className="w-5 h-5 text-hap-purpleHi" /> Secrets &amp; Vault leases
          </h1>
          <p className="text-sm text-white/60">
            Issue short-lived credentials via Vault. {leases.length} active lease{leases.length === 1 ? "" : "s"}.
            {leases.some((l) => !l.live) && (
              <span className="ml-2 text-amber-300">
                <AlertTriangle className="inline w-3 h-3 mr-1" />
                Vault is in mock mode \u2014 set <code className="font-mono">VAULT_ADDR</code> + <code className="font-mono">VAULT_TOKEN</code> to issue real leases.
              </span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => { setIssueResult(null); setShowIssue(true); }}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40"
          >
            <Plus className="w-3.5 h-3.5" /> Issue lease
          </button>
          <button
            onClick={refresh}
            disabled={loading}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50"
          >
            <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="text-xs text-hap-danger border border-hap-danger/40 rounded-lg p-2 bg-hap-danger/5">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Backends */}
        <div className="glass rounded-2xl p-4">
          <div className="text-xs uppercase tracking-wider text-white/50 mb-2">
            Declared backends ({backends.length})
          </div>
          <div className="space-y-1.5">
            {backends.map((b) => {
              const Icon = FAMILY_ICON[b.family] ?? Key;
              return (
                <div key={`${b.family}/${b.role}`} className="flex items-start gap-2 text-xs border-b border-white/5 pb-1.5">
                  <span className={`text-[9px] uppercase px-1.5 py-0.5 rounded border ${FAMILY_BADGE[b.family]}`}>
                    <Icon className="inline w-3 h-3 mr-0.5" />
                    {b.family}
                  </span>
                  <div className="flex-1 min-w-0">
                    <div className="font-mono text-white/80">{b.role}</div>
                    {b.description && <div className="text-[10px] text-white/50">{b.description}</div>}
                    <div className="text-[10px] text-white/40">requires <code className="font-mono">{b.requires_perm}</code></div>
                  </div>
                </div>
              );
            })}
            {backends.length === 0 && <div className="text-xs text-white/40">No backends declared.</div>}
          </div>
        </div>

        {/* Leases */}
        <div className="glass rounded-2xl p-4 lg:col-span-2">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-white/40" />
                <input
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  placeholder="Filter\u2026"
                  className="text-xs pl-7 pr-3 py-2 rounded-lg bg-white/5 border border-white/10 outline-none focus:border-hap-purpleHi/60 w-56"
                />
              </div>
              <div className="flex items-center gap-1 text-[11px]">
                {(["mine", "all"] as const).map((opt) => (
                  <button
                    key={opt}
                    onClick={() => setScope(opt)}
                    className={`px-2 py-1 rounded border ${
                      scope === opt
                        ? "bg-hap-purple/30 border-hap-purple/60 text-white"
                        : "bg-white/5 border-white/10 text-white/60 hover:text-white"
                    }`}
                  >
                    {opt}
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-1 text-[11px] text-white/60">
                <input
                  type="checkbox"
                  checked={includeExpired}
                  onChange={(e) => setIncludeExpired(e.target.checked)}
                  className="accent-hap-purpleHi"
                />
                expired
              </label>
            </div>
            <div className="text-xs text-white/40">{filtered.length} shown</div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-white/50 uppercase tracking-wider">
                <tr className="border-b border-white/10">
                  <th className="text-left py-2 pr-3">Backend</th>
                  <th className="text-left py-2 pr-3">Role</th>
                  <th className="text-left py-2 pr-3">Issued</th>
                  <th className="text-left py-2 pr-3">Expires</th>
                  <th className="text-left py-2 pr-3">Actor</th>
                  <th className="text-left py-2 pr-3">Lease id</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((l) => (
                  <tr key={l.lease_id} className="border-b border-white/5 hover:bg-white/5">
                    <td className="py-2 pr-3">
                      <span className={`text-[10px] uppercase px-1.5 py-0.5 rounded border ${FAMILY_BADGE[l.backend] ?? "bg-white/5 border-white/10"}`}>
                        {l.backend}
                      </span>
                      {!l.live && (
                        <span className="ml-1 text-[9px] uppercase px-1 py-0.5 rounded bg-white/5 border border-white/10 text-white/50">mock</span>
                      )}
                    </td>
                    <td className="py-2 pr-3 font-mono">{l.role}</td>
                    <td className="py-2 pr-3 text-white/60">{fmt(l.issued_at)}</td>
                    <td className="py-2 pr-3 text-white/60">{fmt(l.expires_at)}</td>
                    <td className="py-2 pr-3 font-mono text-[11px] truncate max-w-[8rem]" title={l.actor_user_id}>{l.actor_user_id}</td>
                    <td className="py-2 pr-3 font-mono text-[10px] text-white/50 truncate max-w-[10rem]" title={l.lease_id}>{l.lease_id}</td>
                    <td className="py-2 pr-3">
                      <button
                        disabled={busy === l.lease_id}
                        onClick={() => revoke(l.lease_id)}
                        className="text-[10px] px-2 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-red-300 hover:bg-hap-danger/25 disabled:opacity-50"
                      >
                        <Trash2 className="w-3 h-3 inline" />
                      </button>
                    </td>
                  </tr>
                ))}
                {filtered.length === 0 && (
                  <tr>
                    <td colSpan={7} className="py-6 text-center text-white/40">
                      No leases match the current filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>

      {/* Issue lease modal */}
      {showIssue && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-6"
          onClick={() => { if (!issueResult) setShowIssue(false); }}
        >
          <div
            className="glass rounded-2xl p-5 max-w-lg w-full"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-3">
              <div className="font-medium text-sm flex items-center gap-2">
                <Plus className="w-4 h-4" /> Issue lease
              </div>
              <button
                onClick={() => { setShowIssue(false); setIssueResult(null); }}
                className="p-1 rounded hover:bg-white/10 text-white/70"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>

            {!issueResult ? (
              <div className="space-y-2">
                <label className="block">
                  <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">Family</div>
                  <select
                    value={issueFamily}
                    onChange={(e) => setIssueFamily(e.target.value as Backend["family"])}
                    className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                  >
                    {(["db", "aws", "kv"] as const).map((f) => (
                      <option key={f} value={f}>{f}</option>
                    ))}
                  </select>
                </label>
                <label className="block">
                  <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">Role / path</div>
                  <input
                    value={issueRole}
                    onChange={(e) => setIssueRole(e.target.value)}
                    list="declared-roles"
                    className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                  />
                  <datalist id="declared-roles">
                    {backends.filter((b) => b.family === issueFamily).map((b) => (
                      <option key={b.role} value={b.role}>{b.description}</option>
                    ))}
                  </datalist>
                </label>
                {issueFamily !== "kv" && (
                  <label className="block">
                    <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">TTL (seconds)</div>
                    <input
                      type="number"
                      value={issueTtl}
                      onChange={(e) => setIssueTtl(e.target.value === "" ? "" : Number(e.target.value))}
                      min={60}
                      max={86400}
                      className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                    />
                  </label>
                )}
                <div className="flex items-center justify-end gap-2 pt-2">
                  <button
                    onClick={() => setShowIssue(false)}
                    className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10"
                  >
                    Cancel
                  </button>
                  <button
                    onClick={issue}
                    disabled={!issueRole.trim() || busy === "issue"}
                    className="text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40 disabled:opacity-50"
                  >
                    {busy === "issue" ? "Issuing\u2026" : "Issue"}
                  </button>
                </div>
              </div>
            ) : (
              <div className="space-y-2">
                <div className="text-xs text-amber-300 flex items-center gap-2">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  Copy this now \u2014 it won't be shown again. Lease expires at {fmt(issueResult.expires_at)}.
                </div>
                <div className="font-mono text-[10px] text-white/50">{issueResult.lease_id}</div>
                <div className="rounded-lg border border-white/10 bg-black/30 p-3">
                  <div className="flex items-center justify-between text-[10px] uppercase tracking-wider text-white/50 mb-1">
                    <span>data</span>
                    <button
                      onClick={() => setShowSecret((v) => !v)}
                      className="flex items-center gap-1 text-white/60 hover:text-white"
                    >
                      {showSecret ? <EyeOff className="w-3 h-3" /> : <Eye className="w-3 h-3" />}
                      {showSecret ? "hide" : "show"}
                    </button>
                  </div>
                  <pre className="text-[11px] font-mono whitespace-pre-wrap break-words">
                    {showSecret
                      ? JSON.stringify(issueResult.data ?? {}, null, 2)
                      : JSON.stringify(
                          Object.fromEntries(
                            Object.keys(issueResult.data ?? {}).map((k) => [k, "\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u2022"]),
                          ),
                          null,
                          2,
                        )}
                  </pre>
                </div>
                <div className="flex items-center justify-end gap-2 pt-2">
                  <button
                    onClick={() => { setShowIssue(false); setIssueResult(null); }}
                    className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10"
                  >
                    Done
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function fmt(seconds: number): string {
  try {
    return new Date(seconds * 1000).toLocaleTimeString();
  } catch {
    return String(seconds);
  }
}
