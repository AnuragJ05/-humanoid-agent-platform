import { useEffect, useMemo, useState } from "react";
import {
  Users as UsersIcon, Plus, Trash2, RefreshCcw, Search, Database,
  ShieldCheck, X, Sparkles, Building2,
} from "lucide-react";
import { api } from "../api/client";

type User = {
  user_id: string;
  tenant_id: string;
  sso_subject: string;
  email: string | null;
  display_name: string | null;
  status: string;
  roles: string[];
  permissions: string[];
  role_ids: string[];
  active: boolean;
};

type Role = {
  id: string;
  name: string;
  description: string | null;
  permissions: string[];
  is_builtin: boolean;
};

type CacheStats = {
  backend: string;
  hits: number;
  misses: number;
  sets: number;
  invalidations: number;
  hit_rate: number;
};

type Tenant = {
  id: string;
  slug: string;
  name: string;
  status: string;
  user_count: number | null;
  immortal: boolean;
};

export function Users() {
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [cache, setCache] = useState<CacheStats | null>(null);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantBusy, setTenantBusy] = useState<string | null>(null);
  const [showTenants, setShowTenants] = useState(false);
  const [newTenantSlug, setNewTenantSlug] = useState("");
  const [newTenantName, setNewTenantName] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [selected, setSelected] = useState<User | null>(null);

  // Create form
  const [showCreate, setShowCreate] = useState(false);
  const [newSubject, setNewSubject] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [newRoles, setNewRoles] = useState<string[]>(["readonly"]);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const [u, r, c] = await Promise.all([
        api<{ users: User[] }>("/api/auth/users?limit=500"),
        api<{ roles: Role[] }>("/api/auth/rbac/roles"),
        api<CacheStats>("/api/auth/cache/stats"),
      ]);
      setUsers(u.users);
      setRoles(r.roles);
      setCache(c);
      // Tenants endpoint requires `tenants.read` — silently swallow 403 so
      // non-admins can still use the Users page.
      try {
        const t = await api<{ tenants: Tenant[] }>("/api/auth/tenants");
        setTenants(t.tenants);
      } catch {
        setTenants([]);
      }
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setLoading(false);
    }
  }

  async function createTenant() {
    if (!newTenantSlug.trim() || !newTenantName.trim()) return;
    setTenantBusy("create");
    try {
      await api("/api/auth/tenants", {
        method: "POST",
        body: JSON.stringify({ slug: newTenantSlug.trim(), name: newTenantName.trim() }),
      });
      setNewTenantSlug(""); setNewTenantName("");
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setTenantBusy(null);
    }
  }

  async function deleteTenant(t: Tenant) {
    if (t.immortal) return;
    if (!confirm(`Delete tenant ${t.slug}? Cascades to users + roles.`)) return;
    setTenantBusy(t.id);
    try {
      await api(`/api/auth/tenants/${t.id}`, { method: "DELETE" });
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setTenantBusy(null);
    }
  }

  useEffect(() => { refresh(); }, []);

  async function bind(user: User, roleId: string) {
    setBusyId(user.user_id);
    try {
      const updated = await api<User>(
        `/api/auth/users/${user.user_id}/roles/${roleId}`,
        { method: "POST" },
      );
      setUsers((prev) => prev.map((u) => (u.user_id === user.user_id ? updated : u)));
      if (selected && selected.user_id === user.user_id) setSelected(updated);
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setBusyId(null);
    }
  }

  async function unbind(user: User, roleId: string) {
    setBusyId(user.user_id);
    try {
      const updated = await api<User>(
        `/api/auth/users/${user.user_id}/roles/${roleId}`,
        { method: "DELETE" },
      );
      setUsers((prev) => prev.map((u) => (u.user_id === user.user_id ? updated : u)));
      if (selected && selected.user_id === user.user_id) setSelected(updated);
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setBusyId(null);
    }
  }

  async function deleteUser(user: User) {
    if (!confirm(`Delete user ${user.sso_subject}?`)) return;
    setBusyId(user.user_id);
    try {
      await api(`/api/auth/users/${user.user_id}`, { method: "DELETE" });
      refresh();
      if (selected && selected.user_id === user.user_id) setSelected(null);
    } catch (e: any) {
      setError(e.message ?? String(e));
    } finally {
      setBusyId(null);
    }
  }

  async function createUser() {
    if (!newSubject.trim() || !newEmail.trim()) return;
    try {
      await api("/api/auth/users", {
        method: "POST",
        body: JSON.stringify({
          sso_subject: newSubject.trim(),
          email: newEmail.trim(),
          display_name: newName.trim() || newSubject.trim(),
          roles: newRoles,
        }),
      });
      setShowCreate(false);
      setNewSubject(""); setNewEmail(""); setNewName(""); setNewRoles(["readonly"]);
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    }
  }

  async function clearCache() {
    try {
      await api("/api/auth/cache/clear", { method: "POST" });
      refresh();
    } catch (e: any) {
      setError(e.message ?? String(e));
    }
  }

  const filtered = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return users;
    return users.filter((u) =>
      [u.sso_subject, u.email ?? "", u.display_name ?? "", u.roles.join(" ")]
        .some((v) => v.toLowerCase().includes(q)),
    );
  }, [users, filter]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <UsersIcon className="w-5 h-5 text-hap-purpleHi" /> Users
          </h1>
          <p className="text-sm text-white/60">
            {users.length} users &middot; {roles.length} roles
            {cache && (
              <span className="ml-1 text-white/40">
                &middot; cache <span className="text-white/70">{cache.backend}</span>
                {" "}({(cache.hit_rate * 100).toFixed(1)}% hit, {cache.invalidations} invalidations)
              </span>
            )}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {tenants.length > 0 && (
            <button
              onClick={() => setShowTenants(true)}
              className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10"
              title={`${tenants.length} tenant${tenants.length === 1 ? "" : "s"}`}
            >
              <Building2 className="w-3.5 h-3.5" /> Tenants ({tenants.length})
            </button>
          )}
          <button
            onClick={clearCache}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10"
          >
            <Database className="w-3.5 h-3.5" /> Clear cache
          </button>
          <button
            onClick={() => setShowCreate(true)}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40"
          >
            <Plus className="w-3.5 h-3.5" /> New user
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

      <div className="glass rounded-2xl p-4">
        <div className="flex items-center justify-between mb-3">
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-white/40" />
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Filter by subject, email, name, role\u2026"
              className="text-xs pl-7 pr-3 py-2 rounded-lg bg-white/5 border border-white/10 outline-none focus:border-hap-purpleHi/60 w-72"
            />
          </div>
          <div className="text-xs text-white/40">{filtered.length} shown</div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-white/50 uppercase tracking-wider">
              <tr className="border-b border-white/10">
                <th className="text-left py-2 pr-3">Subject</th>
                <th className="text-left py-2 pr-3">Display</th>
                <th className="text-left py-2 pr-3">Email</th>
                <th className="text-left py-2 pr-3">Roles</th>
                <th className="text-left py-2 pr-3">Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((u) => (
                <tr key={u.user_id} className="border-b border-white/5 hover:bg-white/5 cursor-pointer" onClick={() => setSelected(u)}>
                  <td className="py-2 pr-3 font-mono text-[11px]">{u.sso_subject}</td>
                  <td className="py-2 pr-3">{u.display_name}</td>
                  <td className="py-2 pr-3 text-white/60">{u.email}</td>
                  <td className="py-2 pr-3">
                    <div className="flex flex-wrap gap-1">
                      {u.roles.length === 0 && <span className="text-white/40 text-[10px]">none</span>}
                      {u.roles.map((r) => (
                        <span key={r} className="text-[10px] px-1.5 py-0.5 rounded bg-hap-purple/15 border border-hap-purple/40 text-hap-purpleHi">
                          {r}
                        </span>
                      ))}
                      {u.permissions.includes("*") && (
                        <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-amber-300 flex items-center gap-1">
                          <Sparkles className="w-3 h-3" /> wildcard
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="py-2 pr-3">
                    <span className={`text-[10px] uppercase px-1.5 py-0.5 rounded border ${
                      u.active
                        ? "bg-hap-success/15 border-hap-success/40 text-hap-success"
                        : "bg-white/5 border-white/10 text-white/50"
                    }`}>
                      {u.status}
                    </span>
                  </td>
                  <td className="py-2 pr-3 text-right">
                    <button
                      disabled={busyId === u.user_id}
                      onClick={(e) => { e.stopPropagation(); deleteUser(u); }}
                      className="text-[10px] px-2 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-red-300 hover:bg-hap-danger/25 disabled:opacity-50"
                    >
                      <Trash2 className="w-3 h-3 inline" />
                    </button>
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-6 text-center text-white/40">
                    No users match the current filter.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Detail / role-binding modal */}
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
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-hap-purpleHi" />
                <div>
                  <div className="font-mono text-sm">{selected.sso_subject}</div>
                  <div className="text-[11px] text-white/50">{selected.email}</div>
                </div>
              </div>
              <button
                onClick={() => setSelected(null)}
                className="p-1 rounded hover:bg-white/10 text-white/70"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>

            <div className="text-xs text-white/50 uppercase tracking-wider mt-3 mb-1">Bind / unbind roles</div>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {roles.map((r) => {
                const has = selected.role_ids.includes(r.id);
                return (
                  <button
                    key={r.id}
                    disabled={busyId === selected.user_id}
                    onClick={() => has ? unbind(selected, r.id) : bind(selected, r.id)}
                    className={`text-left text-xs px-3 py-2 rounded-lg border transition-colors disabled:opacity-50 ${
                      has
                        ? "bg-hap-purple/30 border-hap-purple/60 text-white"
                        : "bg-white/5 border-white/10 text-white/70 hover:text-white"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono">{r.name}</span>
                      <span className="text-[9px] uppercase">
                        {r.is_builtin ? "built-in" : "custom"}
                      </span>
                    </div>
                    {r.description && <div className="text-[10px] text-white/50 mt-0.5">{r.description}</div>}
                  </button>
                );
              })}
            </div>

            <div className="text-xs text-white/50 uppercase tracking-wider mt-4 mb-1">Effective permissions</div>
            <div className="flex flex-wrap gap-1">
              {selected.permissions.length === 0 && <span className="text-white/40 text-[10px]">(none)</span>}
              {selected.permissions.map((p) => (
                <span
                  key={p}
                  className={`text-[10px] px-1.5 py-0.5 rounded border ${
                    p === "*"
                      ? "bg-amber-500/15 border-amber-500/40 text-amber-300"
                      : "bg-white/5 border-white/10 text-white/70"
                  }`}
                >
                  {p}
                </span>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Tenants modal */}
      {showTenants && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-6"
          onClick={() => setShowTenants(false)}
        >
          <div
            className="glass rounded-2xl p-5 max-w-2xl w-full max-h-[85vh] overflow-auto"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-3">
              <div className="font-medium text-sm flex items-center gap-2">
                <Building2 className="w-4 h-4 text-hap-purpleHi" /> Tenants
              </div>
              <button onClick={() => setShowTenants(false)} className="p-1 rounded hover:bg-white/10 text-white/70">
                <X className="w-3.5 h-3.5" />
              </button>
            </div>

            <table className="w-full text-xs mb-3">
              <thead className="text-white/50 uppercase tracking-wider">
                <tr className="border-b border-white/10">
                  <th className="text-left py-2 pr-3">Slug</th>
                  <th className="text-left py-2 pr-3">Name</th>
                  <th className="text-left py-2 pr-3">Status</th>
                  <th className="text-left py-2 pr-3">Users</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {tenants.map((t) => (
                  <tr key={t.id} className="border-b border-white/5">
                    <td className="py-1.5 pr-3 font-mono">{t.slug}</td>
                    <td className="py-1.5 pr-3">{t.name}</td>
                    <td className="py-1.5 pr-3">
                      <span className={`text-[10px] uppercase px-1.5 py-0.5 rounded border ${
                        t.status === "active"
                          ? "bg-hap-success/15 border-hap-success/40 text-hap-success"
                          : "bg-white/5 border-white/10 text-white/50"
                      }`}>
                        {t.status}
                      </span>
                      {t.immortal && (
                        <span className="ml-1 text-[9px] uppercase px-1 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-amber-300">
                          immortal
                        </span>
                      )}
                    </td>
                    <td className="py-1.5 pr-3 text-white/60">{t.user_count ?? "?"}</td>
                    <td className="py-1.5 pr-3 text-right">
                      <button
                        disabled={t.immortal || tenantBusy === t.id}
                        onClick={() => deleteTenant(t)}
                        className="text-[10px] px-2 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-red-300 hover:bg-hap-danger/25 disabled:opacity-30"
                      >
                        <Trash2 className="w-3 h-3 inline" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            <div className="border-t border-white/5 pt-3">
              <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">Create tenant</div>
              <div className="flex items-center gap-2">
                <input
                  value={newTenantSlug}
                  onChange={(e) => setNewTenantSlug(e.target.value)}
                  placeholder="slug (lowercase-with-hyphens)"
                  className="flex-1 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                />
                <input
                  value={newTenantName}
                  onChange={(e) => setNewTenantName(e.target.value)}
                  placeholder="Display name"
                  className="flex-1 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                />
                <button
                  onClick={createTenant}
                  disabled={!newTenantSlug.trim() || !newTenantName.trim() || tenantBusy === "create"}
                  className="text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40 disabled:opacity-50"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Create modal */}
      {showCreate && (
        <div
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-6"
          onClick={() => setShowCreate(false)}
        >
          <div
            className="glass rounded-2xl p-5 max-w-lg w-full"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between mb-3">
              <div className="font-medium text-sm flex items-center gap-2">
                <Plus className="w-4 h-4" /> New user
              </div>
              <button
                onClick={() => setShowCreate(false)}
                className="p-1 rounded hover:bg-white/10 text-white/70"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="space-y-2">
              <label className="block">
                <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">SSO subject</div>
                <input
                  value={newSubject}
                  onChange={(e) => setNewSubject(e.target.value)}
                  placeholder="alice"
                  className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                />
              </label>
              <label className="block">
                <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">Email</div>
                <input
                  value={newEmail}
                  onChange={(e) => setNewEmail(e.target.value)}
                  placeholder="alice@example.com"
                  className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                />
              </label>
              <label className="block">
                <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">Display name</div>
                <input
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  placeholder="(optional)"
                  className="w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
                />
              </label>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-white/50 mb-1">Initial roles</div>
                <div className="flex flex-wrap gap-1">
                  {roles.map((r) => {
                    const checked = newRoles.includes(r.name);
                    return (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => setNewRoles((prev) =>
                          checked ? prev.filter((x) => x !== r.name) : [...prev, r.name],
                        )}
                        className={`text-[11px] px-2 py-1 rounded border ${
                          checked
                            ? "bg-hap-purple/30 border-hap-purple/60 text-white"
                            : "bg-white/5 border-white/10 text-white/60 hover:text-white"
                        }`}
                      >
                        {r.name}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  onClick={() => setShowCreate(false)}
                  className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10"
                >
                  Cancel
                </button>
                <button
                  onClick={createUser}
                  disabled={!newSubject.trim() || !newEmail.trim()}
                  className="text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40 disabled:opacity-50"
                >
                  Create
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
