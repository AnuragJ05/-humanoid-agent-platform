import { useState } from "react";
import { CheckCircle2, AlertTriangle, FlaskConical, Loader2, FileLock2 } from "lucide-react";
import { api } from "../api/client";

type VerifyResult = {
  verified: number;
  total_examined: number;
  ok: boolean;
  first_break: { id: string; expected: string; stored: string; at: string; action: string } | null;
};

export function AuditVerify() {
  const [busy, setBusy] = useState<"verify" | "tamper" | null>(null);
  const [result, setResult] = useState<VerifyResult | null>(null);
  const [tamperResult, setTamperResult] = useState<{ tampered_id: string; action: string } | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function verify() {
    setBusy("verify");
    setError(null);
    try {
      const r = await api<VerifyResult>("/api/audit/verify");
      setResult(r);
    } catch (e: any) { setError(e.message); }
    finally { setBusy(null); }
  }

  async function tamper() {
    setBusy("tamper");
    setError(null);
    try {
      const r = await api<{ tampered_id: string; action: string }>("/api/audit/_demo_tamper", { method: "POST" });
      setTamperResult(r);
    } catch (e: any) { setError(e.message); }
    finally { setBusy(null); }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
          <FileLock2 className="w-5 h-5" /> Audit Chain Verifier
        </h1>
        <p className="text-sm text-white/60">
          Walks the hash-chained <code className="font-mono">audit_events</code> table, recomputes each
          <code className="font-mono"> this_hash</code> and stops at the first divergence.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="glass rounded-2xl p-5">
          <div className="font-medium mb-3">1. Verify the chain</div>
          <button
            onClick={verify}
            disabled={busy !== null}
            className="px-4 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40 text-sm flex items-center gap-2 disabled:opacity-50"
          >
            {busy === "verify" ? <Loader2 className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
            Verify integrity
          </button>

          {result && (
            <div className="mt-4 space-y-3">
              <div className={`rounded-lg p-3 border ${result.ok ? "border-hap-success/40 bg-hap-success/5" : "border-hap-danger/50 bg-hap-danger/10"}`}>
                <div className="flex items-center gap-2 text-sm">
                  {result.ok ? <CheckCircle2 className="w-4 h-4 text-hap-success" /> : <AlertTriangle className="w-4 h-4 text-hap-danger" />}
                  <strong>{result.ok ? "Chain intact" : "Chain BROKEN"}</strong>
                </div>
                <div className="text-xs text-white/70 mt-1">
                  Verified {result.verified} / {result.total_examined} events.
                </div>
              </div>

              {result.first_break && (
                <div className="rounded-lg p-3 border border-hap-danger/50 bg-hap-danger/5 text-xs space-y-1.5 font-mono">
                  <div className="text-hap-danger uppercase tracking-wider">First divergence</div>
                  <div>id:       {result.first_break.id}</div>
                  <div>action:   {result.first_break.action}</div>
                  <div>at:       {new Date(result.first_break.at).toLocaleString()}</div>
                  <div>expected: <span className="text-hap-success">{result.first_break.expected.slice(0, 32)}…</span></div>
                  <div>stored:   <span className="text-hap-danger">{result.first_break.stored.slice(0, 32)}…</span></div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="glass rounded-2xl p-5">
          <div className="font-medium mb-2">2. Demo tamper (admin)</div>
          <p className="text-xs text-white/60 mb-3">
            Mutates the most recent audit event's payload while leaving its <code className="font-mono">this_hash</code> alone.
            Then re-run "Verify integrity" to see the chain break.
          </p>
          <button
            onClick={tamper}
            disabled={busy !== null}
            className="px-4 py-2 rounded-lg bg-hap-warning/15 border border-hap-warning/40 hover:bg-hap-warning/25 text-sm flex items-center gap-2 disabled:opacity-50"
          >
            {busy === "tamper" ? <Loader2 className="w-4 h-4 animate-spin" /> : <FlaskConical className="w-4 h-4" />}
            Tamper an event
          </button>
          {tamperResult && (
            <div className="mt-4 rounded-lg p-3 border border-hap-warning/40 bg-hap-warning/5 text-xs">
              Tampered event{" "}
              <span className="font-mono">{tamperResult.tampered_id.slice(0, 8)}…</span>{" "}
              (action: <span className="font-mono">{tamperResult.action}</span>). Verify now.
            </div>
          )}
        </div>
      </div>

      {error && (
        <div className="text-sm text-hap-danger border border-hap-danger/40 rounded-lg p-3 bg-hap-danger/5">
          {error} — check that you have <code className="font-mono">audit:read</code> (alice/admin).
        </div>
      )}
    </div>
  );
}
