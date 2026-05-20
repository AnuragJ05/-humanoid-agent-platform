import { useEffect, useState } from "react";
import { Plus, Save, Trash2, Loader2, ShieldCheck } from "lucide-react";
import { api } from "../api/client";

type Role = {
  id: string;
  name: string;
  description: string | null;
  permissions: string[];
  is_builtin: boolean;
};

const COMMON_CAPS = [
  "agent:plan",
  "agent:execute",
  "execution:shell.run",
  "execution:git.read",
  "execution:git.write:non-main",
  "execution:k8s.read",
  "execution:docker.read",
  "execution:k8s.apply:non-prod",
  "execution:k8s.apply:prod",
  "execution:k8s.delete:prod",
  "execution:terraform.apply:non-prod",
  "memory:read",
  "memory:write",
  "connector:jira.read",
  "connector:jira.write",
  "connector:slack.send",
  "connector:github.read",
  "connector:github.write",
  "connector:desktop.read",
  "connector:desktop.write",
  "approval:execute",
  "approval:execute:irreversible",
  "audit:read",
  "admin:users.manage",
  "admin:kill_switch",
];

export function RBACManagement() {
  const [roles, setRoles] = useState<Role[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Record<string, Role>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const r = await api<{ roles: Role[] }>("/api/auth/rbac/roles");
      setRoles(r.roles);
      setEditing(Object.fromEntries(r.roles.map((x) => [x.id, structuredClone(x)])));
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }
  useEffect(() => { refresh(); }, []);

  function togglePerm(roleId: string, cap: string) {
    setEditing((prev) => {
      const r = prev[roleId];
      const has = r.permissions.includes(cap);
      const next = { ...r, permissions: has ? r.permissions.filter((c) => c !== cap) : [...r.permissions, cap] };
      return { ...prev, [roleId]: next };
    });
  }

  async function save(roleId: string) {
    setBusyId(roleId);
    setError(null);
    try {
      const r = editing[roleId];
      await api(`/api/auth/rbac/roles/${roleId}`, {
        method: "PUT",
        body: JSON.stringify({ name: r.name, description: r.description, permissions: r.permissions }),
      });
      await refresh();
    } catch (e: any) { setError(e.message); }
    finally { setBusyId(null); }
  }

  async function remove(roleId: string) {
    if (!confirm("Delete this custom role?")) return;
    setBusyId(roleId);
    try {
      await api(`/api/auth/rbac/roles/${roleId}`, { method: "DELETE" });
      await refresh();
    } catch (e: any) { setError(e.message); }
    finally { setBusyId(null); }
  }

  async function createRole() {
    const name = prompt("Role name (lowercase, no spaces):");
    if (!name) return;
    try {
      await api("/api/auth/rbac/roles", {
        method: "POST",
        body: JSON.stringify({ name, description: "", permissions: [] }),
      });
      await refresh();
    } catch (e: any) { setError(e.message); }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <ShieldCheck className="w-5 h-5" /> RBAC
          </h1>
          <p className="text-sm text-white/60">Edit role permissions live. Built-in roles cannot be renamed/deleted.</p>
        </div>
        <button
          onClick={createRole}
          className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40"
        >
          <Plus className="w-3.5 h-3.5" /> New role
        </button>
      </div>

      {error && (
        <div className="text-xs text-hap-danger border border-hap-danger/40 rounded-lg p-2 bg-hap-danger/5">
          {error} — only <strong>admin</strong> can mutate roles.
        </div>
      )}

      {loading && <div className="text-white/50 text-sm">Loading…</div>}

      <div className="glass rounded-2xl p-4 overflow-auto scrollbar-thin">
        <table className="w-full text-xs">
          <thead className="text-white/60">
            <tr className="border-b border-white/5">
              <th className="text-left py-2 pr-3 sticky left-0 bg-hap-panel z-10">capability</th>
              {roles.map((r) => (
                <th key={r.id} className="px-2 py-2 align-bottom">
                  <div className="flex flex-col items-center gap-1">
                    <span className="font-mono">{r.name}</span>
                    {r.is_builtin
                      ? <span className="text-[9px] uppercase text-white/40">built-in</span>
                      : <span className="text-[9px] uppercase text-hap-mint">custom</span>}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {COMMON_CAPS.map((cap) => (
              <tr key={cap} className="border-b border-white/5">
                <td className="py-1.5 pr-3 font-mono text-white/80 sticky left-0 bg-hap-panel">{cap}</td>
                {roles.map((r) => {
                  const e = editing[r.id];
                  const has = e?.permissions.includes(cap) || e?.permissions.includes("*");
                  return (
                    <td key={r.id + cap} className="text-center px-2">
                      <input
                        type="checkbox"
                        checked={has || false}
                        onChange={() => togglePerm(r.id, cap)}
                        disabled={busyId === r.id || e?.permissions.includes("*")}
                      />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td className="py-2 sticky left-0 bg-hap-panel"></td>
              {roles.map((r) => (
                <td key={r.id} className="text-center px-2 py-2">
                  <div className="flex flex-col gap-1 items-center">
                    <button
                      onClick={() => save(r.id)}
                      disabled={busyId === r.id}
                      className="text-[10px] px-2 py-0.5 rounded bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40 flex items-center gap-1 disabled:opacity-50"
                    >
                      {busyId === r.id ? <Loader2 className="w-3 h-3 animate-spin" /> : <Save className="w-3 h-3" />}
                      Save
                    </button>
                    {!r.is_builtin && (
                      <button
                        onClick={() => remove(r.id)}
                        disabled={busyId === r.id}
                        className="text-[10px] px-2 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 hover:bg-hap-danger/25 flex items-center gap-1 disabled:opacity-50"
                      >
                        <Trash2 className="w-3 h-3" /> Delete
                      </button>
                    )}
                  </div>
                </td>
              ))}
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}
