import { useEffect, useState } from "react";
import {
  Siren, RefreshCcw, AlertTriangle, Activity, ShieldOff,
  Pause, Play, Skull, Server, Vault, X, CheckCircle2, XCircle,
} from "lucide-react";
import { api } from "../api/client";

type Overview = {
  sessions_total: number;
  tasks_active: number;
  approvals_pending: number;
  recent_classifier_levels: Record<string, number>;
  active_tasks: { id: string; title: string; status: string }[];
};

type Session = {
  id: string;
  user_id: string;
  active_role: string;
  mode: string;
  started_at: string;
};

type RunningTask = {
  task_id: string;
  session_id: string;
  user_id: string;
  tenant_id: string;
};

type IncidentState = {
  state: "running" | "draining" | "killed";
  last_actor: string | null;
  last_reason: string | null;
  changed_at: number | null;
  in_flight: number;
  accepting_new_tasks: boolean;
  last_kill_results: Record<string, any>;
  running: RunningTask[];
};

type DownstreamResult = {
  status_code: number;
  ok: boolean;
  body?: any;
  error?: string;
};

type KillResult = {
  aborted_tasks: number;
  rejected_approvals: number;
  in_flight_cancelled: number;
  downstream: { execution?: DownstreamResult; security_vault?: DownstreamResult };
  at: string;
  state: IncidentState;
};

const STATE_BADGE: Record<IncidentState["state"], string> = {
  running: "bg-hap-success/15 border-hap-success/40 text-hap-success",
  draining: "bg-amber-500/15 border-amber-500/40 text-amber-300",
  killed: "bg-red-500/15 border-red-500/40 text-red-300",
};

export function IncidentCommand() {
  const [ov, setOv] = useState<Overview | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [incident, setIncident] = useState<IncidentState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmKill, setConfirmKill] = useState(false);
  const [killResult, setKillResult] = useState<KillResult | null>(null);
  const [reason, setReason] = useState("");

  async function refresh() {
    setBusy(true);
    setError(null);
    try {
      const [o, s, i] = await Promise.all([
        api<Overview>("/api/agent/admin/overview"),
        api<{ sessions: Session[] }>("/api/agent/admin/active_sessions"),
        api<IncidentState>("/api/agent/admin/incident/state"),
      ]);
      setOv(o);
      setSessions(s.sessions);
      setIncident(i);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, []);

  async function transition(path: string, body: object | null = null) {
    setBusy(true);
    setError(null);
    try {
      await api(path, {
        method: "POST",
        body: JSON.stringify(body ?? { reason: reason.trim() || null }),
      });
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function killAll() {
    setBusy(true);
    setError(null);
    try {
      const r = await api<KillResult>("/api/agent/admin/kill_all", {
        method: "POST",
        body: JSON.stringify({ reason: reason.trim() || null, downstream: true }),
      });
      setKillResult(r);
      setConfirmKill(false);
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function killTask(id: string) {
    if (!confirm(`Cancel task ${id.slice(0, 8)}?`)) return;
    setBusy(true);
    try {
      await api(`/api/agent/admin/incident/kill_task/${id}`, { method: "POST" });
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function killSession(sid: string) {
    if (!confirm(`Cancel every task in session ${sid.slice(0, 8)}?`)) return;
    setBusy(true);
    try {
      await api(`/api/agent/admin/incident/kill_session/${sid}`, { method: "POST" });
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function killUser(uid: string) {
    if (!confirm(`Cancel everything owned by user ${uid.slice(0, 8)}?`)) return;
    setBusy(true);
    try {
      await api(`/api/agent/admin/incident/kill_user/${uid}`, { method: "POST" });
      await refresh();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <Siren className="w-5 h-5 text-hap-danger" />
            Incident Command Center
          </h1>
          <p className="text-sm text-white/60 flex items-center gap-2">
            Admin-only.
            {incident && (
              <span className={`text-[10px] uppercase tracking-wider px-2 py-0.5 rounded border ${STATE_BADGE[incident.state]}`}>
                {incident.state}
              </span>
            )}
            {incident?.last_actor && (
              <span className="text-white/40">
                changed by <span className="font-mono text-white/60">{incident.last_actor.slice(0, 12)}</span>
                {incident.last_reason && <> &middot; "{incident.last_reason}"</>}
              </span>
            )}
          </p>
        </div>
        <button onClick={refresh} disabled={busy} className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50">
          <RefreshCcw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {error && (
        <div className="text-sm text-hap-danger border border-hap-danger/40 rounded-lg p-3 bg-hap-danger/5">
          {error} \u2014 you may not have <code className="font-mono">admin:kill_switch</code>. Switch to <strong>alice (admin)</strong> in the top bar.
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="Sessions"          value={ov?.sessions_total ?? "\u2014"} />
        <Stat label="Active tasks"      value={ov?.tasks_active ?? "\u2014"}     accent="from-hap-purple to-hap-purpleHi" />
        <Stat label="In-flight drives"  value={incident?.in_flight ?? "\u2014"}  accent="from-amber-500 to-hap-warning" />
        <Stat label="Pending approvals" value={ov?.approvals_pending ?? "\u2014"} accent="from-hap-warning to-hap-purple" />
      </div>

      {/* State controller */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass rounded-2xl p-5">
          <div className="font-medium flex items-center gap-2 mb-3">
            <ShieldOff className="w-4 h-4 text-hap-danger" /> Fleet controls
          </div>
          <p className="text-xs text-white/60 mb-3">
            <strong>Drain</strong> stops accepting new tasks but lets in-flight finish.
            <strong className="ml-1">Kill</strong> also cancels every running drive and fans out to execution-service (wipe sandboxes) + security-service (revoke Vault leases).
          </p>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason (audited)"
            className="w-full text-xs px-3 py-2 mb-3 rounded-lg bg-white/5 border border-white/10"
          />
          <div className="grid grid-cols-3 gap-2">
            <button
              onClick={() => transition("/api/agent/admin/incident/drain")}
              disabled={busy || incident?.state !== "running"}
              className="flex items-center justify-center gap-2 text-xs px-3 py-2 rounded-lg bg-amber-500/15 border border-amber-500/40 hover:bg-amber-500/25 disabled:opacity-50"
            >
              <Pause className="w-3.5 h-3.5" /> Drain
            </button>
            <button
              onClick={() => transition("/api/agent/admin/incident/resume")}
              disabled={busy || incident?.state === "running"}
              className="flex items-center justify-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-success/15 border border-hap-success/40 hover:bg-hap-success/25 disabled:opacity-50"
            >
              <Play className="w-3.5 h-3.5" /> Resume
            </button>
            <button
              onClick={() => setConfirmKill(true)}
              disabled={busy}
              className="flex items-center justify-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-danger/15 border border-hap-danger/40 hover:bg-hap-danger/25 disabled:opacity-50"
            >
              <Skull className="w-3.5 h-3.5" /> Kill all
            </button>
          </div>

          {confirmKill && (
            <div className="mt-3 p-3 border border-hap-danger/40 bg-hap-danger/5 rounded-lg space-y-2">
              <div className="text-xs text-hap-warning flex items-center gap-2">
                <AlertTriangle className="w-3.5 h-3.5" />
                This cancels every in-flight drive, wipes sandboxes, AND revokes Vault leases. Continue?
              </div>
              <div className="flex gap-2">
                <button
                  onClick={() => setConfirmKill(false)}
                  className="flex-1 text-xs px-3 py-2 rounded-lg border border-white/10 hover:bg-white/5"
                >
                  Cancel
                </button>
                <button
                  onClick={killAll}
                  disabled={busy}
                  className="flex-1 text-xs px-3 py-2 rounded-lg bg-hap-danger/30 border border-hap-danger/50 hover:bg-hap-danger/40 disabled:opacity-50"
                >
                  Yes \u2014 kill everything
                </button>
              </div>
            </div>
          )}

          {killResult && (
            <div className="mt-3 p-3 rounded-lg border border-hap-success/40 bg-hap-success/5 text-xs space-y-2">
              <div className="flex items-center justify-between">
                <span>
                  \u2713 cancelled {killResult.in_flight_cancelled} drives \u00b7 aborted {killResult.aborted_tasks} tasks \u00b7
                  rejected {killResult.rejected_approvals} approvals
                </span>
                <button onClick={() => setKillResult(null)}>
                  <X className="w-3 h-3 text-white/40" />
                </button>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <DownstreamCard
                  label="execution-service"
                  Icon={Server}
                  result={killResult.downstream.execution}
                />
                <DownstreamCard
                  label="security \u00b7 vault"
                  Icon={Vault}
                  result={killResult.downstream.security_vault}
                />
              </div>
            </div>
          )}
        </div>

        <div className="glass rounded-2xl p-5">
          <div className="font-medium flex items-center gap-2 mb-3">
            <Activity className="w-4 h-4" /> In-flight drives ({incident?.running.length ?? 0})
          </div>
          {(!incident || incident.running.length === 0) && (
            <div className="text-sm text-white/50">No drives running right now.</div>
          )}
          <div className="space-y-1.5 max-h-72 overflow-auto pr-1">
            {incident?.running.map((r) => (
              <div key={r.task_id} className="flex items-center justify-between text-xs border-b border-white/5 pb-1.5">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="font-mono text-white/80">{r.task_id.slice(0, 8)}</span>
                  <span className="text-white/40">session</span>
                  <span className="font-mono text-white/60">{r.session_id.slice(0, 8)}</span>
                  <span className="text-white/40">user</span>
                  <span className="font-mono text-white/60 truncate">{r.user_id}</span>
                </div>
                <div className="flex items-center gap-1">
                  <button
                    onClick={() => killTask(r.task_id)}
                    className="text-[10px] px-1.5 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-red-300 hover:bg-hap-danger/25"
                    title="Cancel this task"
                  >
                    task
                  </button>
                  <button
                    onClick={() => killSession(r.session_id)}
                    className="text-[10px] px-1.5 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-red-300 hover:bg-hap-danger/25"
                    title="Cancel every task in this session"
                  >
                    session
                  </button>
                  <button
                    onClick={() => killUser(r.user_id)}
                    className="text-[10px] px-1.5 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-red-300 hover:bg-hap-danger/25"
                    title="Cancel everything owned by this user"
                  >
                    user
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Active sessions table (kept from previous version) */}
      <div className="glass rounded-2xl p-5">
        <div className="font-medium flex items-center gap-2 mb-3">
          <Activity className="w-4 h-4" /> Active sessions
          </div>
          {sessions.length === 0 && <div className="text-sm text-white/50">No active sessions.</div>}
          <table className="w-full text-xs">
            <thead className="text-white/50">
              <tr>
                <th className="text-left py-1">id</th>
                <th>user</th>
                <th>role</th>
                <th>mode</th>
                <th>started</th>
              </tr>
            </thead>
            <tbody>
              {sessions.map((s) => (
                <tr key={s.id} className="border-t border-white/5">
                <td className="py-1 font-mono">{s.id.slice(0, 8)}\u2026</td>
                <td className="font-mono">{s.user_id.slice(0, 8)}\u2026</td>
                  <td className="text-white/70">{s.active_role}</td>
                  <td>{s.mode}</td>
                  <td className="text-white/50">{new Date(s.started_at).toLocaleTimeString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
          </div>
  );
}

function DownstreamCard({
  label, Icon, result,
}: {
  label: string;
  Icon: typeof Server;
  result: DownstreamResult | undefined;
}) {
  if (!result) {
    return (
      <div className="flex items-center gap-2 text-[10px] text-white/40 px-2 py-1.5 rounded bg-white/5 border border-white/10">
        <Icon className="w-3 h-3" /> {label} \u00b7 not called
      </div>
    );
  }
  return (
    <div
      className={`flex items-center gap-2 text-[10px] px-2 py-1.5 rounded border ${
        result.ok
          ? "bg-hap-success/10 border-hap-success/30 text-hap-success"
          : "bg-red-500/10 border-red-500/30 text-red-300"
      }`}
      title={result.error || JSON.stringify(result.body)}
    >
      <Icon className="w-3 h-3" />
      {label}
      {result.ok ? <CheckCircle2 className="w-3 h-3 ml-auto" /> : <XCircle className="w-3 h-3 ml-auto" />}
      <span className="font-mono">{result.status_code || "err"}</span>
    </div>
  );
}

function Stat({ label, value, accent }: { label: string; value: any; accent?: string }) {
  return (
    <div className="glass rounded-2xl p-4">
      <div className={`w-1 h-6 rounded bg-gradient-to-b ${accent ?? "from-hap-purple to-hap-purpleHi"} mb-2`} />
      <div className="text-2xl font-semibold">{value}</div>
      <div className="text-xs text-white/60">{label}</div>
    </div>
  );
}
