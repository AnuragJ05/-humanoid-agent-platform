import { useEffect, useRef, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ShieldAlert, AlertTriangle, Check, X, Clock } from "lucide-react";
import { api } from "../../api/client";
import { useAgentStore, type ApprovalRequest } from "../../store/useAgentStore";

const tone: Record<string, string> = {
  safe:         "border-hap-success/40 bg-hap-success/5 text-hap-success",
  caution:      "border-hap-warning/40 bg-hap-warning/5 text-hap-warning",
  destructive:  "border-hap-warning/60 bg-hap-warning/10 text-hap-warning",
  irreversible: "border-hap-danger/60 bg-hap-danger/10 text-hap-danger",
};

const HOLD_MS_BY_LEVEL: Record<string, number> = {
  safe: 0, caution: 0, destructive: 800, irreversible: 1500,
};

export function ApprovalModal() {
  const approvals = useAgentStore((s) => s.pendingApprovals);
  const removeApproval = useAgentStore((s) => s.removeApproval);
  const top = approvals[0];

  if (!top) return null;
  return (
    <AnimatePresence>
      <ApprovalCard key={top.approval_id} approval={top} onClose={() => removeApproval(top.approval_id)} />
    </AnimatePresence>
  );
}

function ApprovalCard({
  approval,
  onClose,
}: {
  approval: ApprovalRequest;
  onClose: () => void;
}) {
  const a = approval.assessment;
  const holdMs = HOLD_MS_BY_LEVEL[a.level] ?? 0;
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [holdProgress, setHoldProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const holdTimer = useRef<number | null>(null);
  const holdStart = useRef<number>(0);
  const decidedRef = useRef(false);

  useEffect(() => {
    decidedRef.current = false;
  }, [approval.approval_id]);

  useEffect(() => () => { if (holdTimer.current) cancelAnimationFrame(holdTimer.current); }, []);

  async function decide(decision: "approved" | "rejected") {
    setBusy(decision === "approved" ? "approve" : "reject");
    setError(null);
    try {
      await api(`/api/security/approvals/${approval.approval_id}/decide`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          capability: approval.capability,
          args: approval.args,
        }),
      });
      onClose();
    } catch (e: any) {
      decidedRef.current = false;
      setError(e.message || "decide failed");
      setBusy(null);
    }
  }

  function stopHoldVisual() {
    if (holdTimer.current) cancelAnimationFrame(holdTimer.current);
    holdTimer.current = null;
  }

  /** Progress bar; also commits when duration reached while still pressed (no release timing race). */
  function startHold() {
    decidedRef.current = false;
    stopHoldVisual();
    holdStart.current = performance.now();
    const tick = () => {
      const elapsed = performance.now() - holdStart.current;
      const p = Math.min(1, elapsed / holdMs);
      setHoldProgress(p);
      if (holdMs > 0 && p >= 1 && !decidedRef.current && busy === null) {
        decidedRef.current = true;
        stopHoldVisual();
        void decide("approved");
        return;
      }
      if (p < 1) {
        holdTimer.current = requestAnimationFrame(tick);
      }
    };
    holdTimer.current = requestAnimationFrame(tick);
  }

  /** Backup: approve on release if hold was long enough (covers edge cases where rAF was throttled). */
  function endHold() {
    const elapsed = performance.now() - holdStart.current;
    stopHoldVisual();
    setHoldProgress(0);
    if (holdMs > 0 && elapsed >= holdMs && !decidedRef.current && busy === null) {
      decidedRef.current = true;
      void decide("approved");
    }
  }

  function cancelHold() {
    stopHoldVisual();
    setHoldProgress(0);
  }

  const cmd = approval.diff_preview?.command || approval.args?.command || "";

  return (
    <motion.div
      className="fixed inset-0 z-[100] grid place-items-center bg-black/60 backdrop-blur-sm"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
    >
      <motion.div
        initial={{ scale: 0.9, opacity: 0, y: 20 }}
        animate={{ scale: 1, opacity: 1, y: 0 }}
        exit={{ scale: 0.95, opacity: 0 }}
        transition={{ type: "spring", stiffness: 280, damping: 26 }}
        className="glass rounded-2xl shadow-hap-glow w-[min(640px,92vw)] overflow-hidden"
      >
        <div className={`flex items-center gap-3 px-5 py-3 border-b border-white/10 ${tone[a.level] ?? ""}`}>
          {a.level === "irreversible" || a.level === "destructive" ? (
            <AlertTriangle className="w-5 h-5" />
          ) : (
            <ShieldAlert className="w-5 h-5" />
          )}
          <div className="flex-1">
            <div className="text-xs uppercase tracking-widest opacity-70">Approval required · {a.level}</div>
            <div className="text-base font-semibold mt-0.5 text-white">
              {humanizeCapability(approval.capability)}
            </div>
          </div>
          <div className="text-xs flex items-center gap-1 opacity-80">
            <Clock className="w-3 h-3" /> expires {new Date(approval.expires_at).toLocaleTimeString()}
          </div>
        </div>

        <div className="p-5 space-y-4 text-sm">
          <div className="grid grid-cols-2 gap-3">
            <Field label="Risk score">
              <span className="text-2xl font-semibold">{a.score}</span>
              <span className="text-white/40 text-sm"> / 100</span>
            </Field>
            <Field label="Environment">
              <span className={a.target_env === "prod" ? "text-hap-warning" : ""}>{a.target_env}</span>
            </Field>
            <Field label="Reversibility">{a.reversibility}</Field>
            <Field label="Blast radius">{a.blast_radius}</Field>
          </div>

          {cmd && (
            <div>
              <div className="text-[11px] uppercase tracking-wider text-white/50 mb-1">Command</div>
              <pre className="font-mono text-xs bg-black/40 rounded-lg p-3 whitespace-pre-wrap text-white/90 max-h-32 overflow-auto">
                {cmd}
              </pre>
            </div>
          )}

          {a.reasons?.length > 0 && (
            <div>
              <div className="text-[11px] uppercase tracking-wider text-white/50 mb-1">Why this is risky</div>
              <ul className="text-xs space-y-1 text-white/80 list-disc list-inside">
                {a.reasons.map((r) => <li key={r}>{r}</li>)}
              </ul>
            </div>
          )}

          {approval.two_person && (
            <div className="text-xs text-hap-warning border border-hap-warning/40 rounded-lg p-2 bg-hap-warning/5">
              <strong>Two-person rule:</strong> a different approver must also sign before execution.
            </div>
          )}

          {error && (
            <div className="text-xs text-hap-danger border border-hap-danger/40 rounded-lg p-2 bg-hap-danger/5">
              {error}
            </div>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 px-5 py-3 border-t border-white/10">
          <button
            type="button"
            onClick={() => decide("rejected")}
            disabled={busy !== null}
            className="px-4 py-2 rounded-lg text-sm border border-white/10 hover:bg-white/5 flex items-center gap-2 disabled:opacity-50"
          >
            <X className="w-4 h-4" /> Reject
          </button>
          {holdMs === 0 ? (
            <button
              type="button"
              onClick={() => decide("approved")}
              disabled={busy !== null}
              className="px-4 py-2 rounded-lg text-sm bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40 flex items-center gap-2 disabled:opacity-50"
            >
              <Check className="w-4 h-4" /> Approve
            </button>
          ) : (
            <button
              type="button"
              onPointerDown={(e) => {
                if (e.button !== 0) return;
                (e.currentTarget as HTMLButtonElement).setPointerCapture(e.pointerId);
                startHold();
              }}
              onPointerUp={(e) => {
                if (e.pointerType === "mouse" && e.button !== 0) return;
                endHold();
                const el = e.currentTarget as HTMLButtonElement;
                if (el.hasPointerCapture(e.pointerId)) el.releasePointerCapture(e.pointerId);
              }}
              onPointerCancel={cancelHold}
              onLostPointerCapture={cancelHold}
              disabled={busy !== null}
              className="relative px-4 py-2 rounded-lg text-sm bg-hap-danger/15 border border-hap-danger/50 hover:bg-hap-danger/25 flex items-center gap-2 disabled:opacity-50 overflow-hidden touch-none select-none"
            >
              <span
                className="absolute inset-y-0 left-0 bg-hap-danger/30 transition-[width]"
                style={{ width: `${holdProgress * 100}%` }}
              />
              <span className="relative flex items-center gap-2">
                <Check className="w-4 h-4" />
                Hold to approve · {a.level}
              </span>
            </button>
          )}
        </div>
      </motion.div>
    </motion.div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="bg-white/5 rounded-lg border border-white/10 p-3">
      <div className="text-[10px] uppercase tracking-wider text-white/50">{label}</div>
      <div className="mt-1 text-white">{children}</div>
    </div>
  );
}

function humanizeCapability(cap: string): string {
  return cap
    .replace(/^execution:/, "")
    .replace(/^connector:/, "")
    .replace(/[._:]/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
