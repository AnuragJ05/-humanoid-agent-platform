import { Activity, GitPullRequest, ListChecks, ServerCog, ShieldCheck, Cpu } from "lucide-react";
import { useAgentStore } from "../store/useAgentStore";

export function Dashboard() {
  const events = useAgentStore((s) => s.events);
  const connected = useAgentStore((s) => s.connected);
  const pending = useAgentStore((s) => s.pendingApprovals);

  const stats = [
    { label: "Realtime",        value: connected ? "● live" : "● off",   Icon: Activity,        accent: "from-hap-mint to-hap-purpleHi" },
    { label: "Open approvals",  value: String(pending.length),          Icon: ShieldCheck,     accent: "from-hap-warning to-hap-purple" },
    { label: "Events streamed", value: String(events.length),           Icon: ListChecks,      accent: "from-hap-purple to-hap-purpleHi" },
    { label: "Pull requests",   value: "—",                             Icon: GitPullRequest,  accent: "from-hap-mint to-hap-purpleHi" },
    { label: "Agents online",   value: "9/9",                           Icon: Cpu,             accent: "from-hap-purpleHi to-hap-mint" },
    { label: "Sandboxes",       value: "—",                             Icon: ServerCog,       accent: "from-hap-mint to-hap-purple" },
  ];

  const reasoning = events
    .filter((e) =>
      e.type === "task.created" ||
      e.type === "plan.ready" ||
      e.type === "step.classified" ||
      e.type === "approval.requested" ||
      e.type === "approval.decided" ||
      e.type === "step.completed" ||
      e.type === "task.completed" ||
      e.type === "task.failed"
    )
    .slice(-12)
    .reverse();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold neon-text">Command Center</h1>
        <p className="text-sm text-white/60">Live snapshot of your HumynX fleet.</p>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
        {stats.map(({ label, value, Icon, accent }) => (
          <div key={label} className="glass rounded-2xl p-4">
            <div className={`w-9 h-9 rounded-xl bg-gradient-to-br ${accent} grid place-items-center mb-3 shadow-hap-glow`}>
              <Icon className="w-4 h-4 text-white" />
            </div>
            <div className="text-2xl font-semibold">{value}</div>
            <div className="text-xs text-white/60">{label}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="glass rounded-2xl p-5 lg:col-span-2">
          <div className="flex items-center justify-between mb-3">
            <div className="font-medium">AI Reasoning Stream</div>
            <span className={`text-[10px] uppercase tracking-widest ${connected ? "text-hap-mint" : "text-hap-danger"}`}>
              {connected ? "live" : "offline"}
            </span>
          </div>
          <div className="font-mono text-xs space-y-1 text-white/70 max-h-72 overflow-auto scrollbar-thin">
            {reasoning.length === 0 && (
              <div className="text-white/40 italic">
                No events yet. Open the Live Agent Console and submit a goal.
              </div>
            )}
            {reasoning.map((e: any, i) => (
              <Line key={i} e={e} />
            ))}
          </div>
        </div>

        <div className="glass rounded-2xl p-5">
          <div className="font-medium mb-3">Pending approvals</div>
          {pending.length === 0 && (
            <div className="text-xs text-white/50">No approvals waiting. Issue a risky command to see HumynX pause.</div>
          )}
          <ul className="space-y-3 text-sm">
            {pending.map((a) => (
              <li
                key={a.approval_id}
                className={`p-3 rounded-xl border ${
                  a.assessment.level === "irreversible"
                    ? "border-hap-danger/40 bg-hap-danger/5"
                    : "border-hap-warning/40 bg-hap-warning/5"
                }`}
              >
                <div className="font-medium truncate">{a.capability}</div>
                <div className="text-xs text-white/60">
                  {a.assessment.level} · score {a.assessment.score} · {a.assessment.target_env}
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function Line({ e }: { e: any }) {
  const map: Record<string, string> = {
    "task.created": "text-hap-purpleHi",
    "plan.ready": "text-hap-mint",
    "step.classified": "text-hap-purpleHi",
    "approval.requested": "text-hap-warning",
    "approval.decided": "text-hap-mint",
    "step.completed": "text-hap-success",
    "task.completed": "text-hap-success",
    "task.failed": "text-hap-danger",
  };
  const cls = map[e.type] || "text-white/60";
  let body = "";
  switch (e.type) {
    case "task.created":      body = `goal accepted, role=${e.role}`; break;
    case "plan.ready":        body = `${e.steps?.length} step plan`; break;
    case "step.classified":   body = `step ${e.idx}: ${e.assessment.level} (${e.assessment.score})`; break;
    case "approval.requested":body = `${e.capability} → APPROVAL REQUIRED`; break;
    case "approval.decided":  body = `${e.decision}`; break;
    case "step.completed":    body = `step ${e.idx}: ok`; break;
    case "task.completed":    body = "task succeeded"; break;
    case "task.failed":       body = "task failed"; break;
  }
  return (
    <div>
      <span className={cls}>[{e.type}]</span> <span>{body}</span>
    </div>
  );
}
