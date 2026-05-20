import { useEffect, useState } from "react";
import { ShieldCheck, AlertTriangle, Clock, RefreshCcw, Check, X } from "lucide-react";
import { api } from "../api/client";

type Approval = {
  id: string;
  step_id: string;
  requested_by: string;
  requested_at: string;
  decision: string | null;
  decided_by: string | null;
  decided_at: string | null;
  diff_preview: { command?: string } | null;
  blast_radius: { count?: number } | null;
  expires_at: string;
  two_person: boolean;
  cosignatures: string[];
};

const tone = (a: Approval) =>
  a.two_person ? "border-hap-danger/40 bg-hap-danger/5" :
                  "border-hap-warning/40 bg-hap-warning/5";

export function Approvals() {
  const [items, setItems] = useState<Approval[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const r = await api<{ approvals: Approval[] }>("/api/security/approvals");
      setItems(r.approvals);
    } catch (e: any) {
      setError(e.message || "failed to load");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { refresh(); }, []);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text">Approval Queue</h1>
          <p className="text-sm text-white/60">All pending human-in-the-loop decisions across the fleet.</p>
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

      {error && <div className="text-sm text-hap-danger">{error}</div>}

      {!loading && items.length === 0 && (
        <div className="glass rounded-2xl p-10 text-center text-white/60">
          No pending approvals. Submit a risky goal in the Live Agent Console to populate the queue.
        </div>
      )}

      <div className="grid gap-3">
        {items.map((a) => (
          <ApprovalRow key={a.id} approval={a} onDecided={refresh} />
        ))}
      </div>
    </div>
  );
}

function ApprovalRow({ approval, onDecided }: { approval: Approval; onDecided: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const cmd = approval.diff_preview?.command || "(no preview)";
  const cosigners = approval.cosignatures || [];
  const isFirstApprover = approval.two_person && cosigners.length === 0;
  const needsCosigner = approval.two_person && cosigners.length === 1;

  async function decide(decision: "approved" | "rejected") {
    setBusy(true);
    setError(null);
    try {
      await api(`/api/security/approvals/${approval.id}/decide`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          capability: "execution:k8s.read",
          args: { command: cmd, session_id: "demo" },
        }),
      });
      onDecided();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className={`rounded-2xl border ${tone(approval)} p-4 space-y-3`}>
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          {approval.two_person ? <AlertTriangle className="w-4 h-4 text-hap-danger" /> : <ShieldCheck className="w-4 h-4 text-hap-warning" />}
          <span className="font-mono text-xs text-white/70">{approval.id.slice(0, 8)}…</span>
          {approval.two_person && (
            <span className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded bg-hap-danger/15 border border-hap-danger/40 text-hap-danger">
              two-person · {cosigners.length}/2 signed
            </span>
          )}
        </div>
        <div className="flex items-center gap-1 text-xs text-white/50">
          <Clock className="w-3 h-3" />
          expires {new Date(approval.expires_at).toLocaleTimeString()}
        </div>
      </div>

      <pre className="font-mono text-xs bg-black/40 rounded-lg p-2 max-h-24 overflow-auto whitespace-pre-wrap">
        {cmd}
      </pre>

      {needsCosigner && (
        <div className="text-xs text-hap-warning bg-hap-warning/5 border border-hap-warning/30 rounded-lg p-2">
          ⚠ A different approver must co-sign before this can execute.
        </div>
      )}

      {error && <div className="text-xs text-hap-danger">{error}</div>}

      <div className="flex justify-end gap-2">
        <button
          onClick={() => decide("rejected")}
          disabled={busy}
          className="px-3 py-1.5 text-xs rounded-lg border border-white/10 hover:bg-white/5 flex items-center gap-1.5 disabled:opacity-50"
        >
          <X className="w-3.5 h-3.5" /> Reject
        </button>
        <button
          onClick={() => decide("approved")}
          disabled={busy}
          className="px-3 py-1.5 text-xs rounded-lg bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40 flex items-center gap-1.5 disabled:opacity-50"
        >
          <Check className="w-3.5 h-3.5" />
          {isFirstApprover ? "Sign as approver 1" : needsCosigner ? "Co-sign (final)" : "Approve"}
        </button>
      </div>
    </div>
  );
}
