import { useEffect, useState } from "react";
import { Play, Loader2, CheckCircle2, AlertTriangle, BookOpen, Sparkles } from "lucide-react";
import { api } from "../api/client";
import { useAgentStore } from "../store/useAgentStore";

type Scenario = {
  id: string;
  title: string;
  role: string;
  goal: string;
  description: string;
  expected: string[];
};

export function Scenarios() {
  const events = useAgentStore((s) => s.events);
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [running, setRunning] = useState<string | null>(null);
  const [last, setLast] = useState<{ id: string; sessionId?: string; status: "running" | "done" | "approval" | "error"; msg?: string } | null>(null);

  useEffect(() => {
    api<{ scenarios: Scenario[] }>("/api/agent/scenarios")
      .then((r) => setScenarios(r.scenarios))
      .catch(() => { /* noop */ });
  }, []);

  // Watch event stream to update the "last run" status indicator.
  useEffect(() => {
    const recent = events.slice(-10);
    const ap = recent.find((e) => e.type === "approval.requested");
    const done = recent.find((e) => e.type === "task.completed");
    const failed = recent.find((e) => e.type === "task.failed");
    if (failed && last && last.status === "running") {
      setLast({ ...last, status: "error", msg: "task failed" });
    } else if (done && last && last.status === "running") {
      setLast({ ...last, status: "done", msg: "completed" });
    } else if (ap && last && last.status === "running") {
      setLast({ ...last, status: "approval", msg: "approval requested" });
    }
  }, [events, last]);

  async function run(s: Scenario) {
    setRunning(s.id);
    setLast({ id: s.id, status: "running" });
    try {
      const r: any = await api(`/api/agent/scenarios/${s.id}/run`, { method: "POST" });
      setLast({ id: s.id, sessionId: r.session_id, status: "running" });
    } catch (e: any) {
      setLast({ id: s.id, status: "error", msg: e.message });
    } finally {
      setRunning(null);
    }
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
          <Sparkles className="w-5 h-5 text-hap-purpleHi" />
          Scenario Library
        </h1>
        <p className="text-sm text-white/60">
          One-click demos that exercise every part of the platform. Open the floating avatar to see/hear the agent narrate as it runs.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {scenarios.map((s) => (
          <div key={s.id} className="glass rounded-2xl p-5 flex flex-col">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="font-medium leading-tight">{s.title}</div>
                <div className="text-[11px] uppercase tracking-wider text-white/40 mt-1">{s.role}</div>
              </div>
              <Status last={last} id={s.id} />
            </div>

            <p className="text-xs text-white/60 mt-3 flex-1">{s.description}</p>

            <div className="mt-3 flex flex-wrap gap-1">
              {s.expected.map((t) => (
                <span key={t} className="text-[10px] px-1.5 py-0.5 rounded bg-white/5 border border-white/10 text-white/60">
                  {t}
                </span>
              ))}
            </div>

            <div className="mt-3 text-[11px] font-mono text-white/40 italic line-clamp-2">
              <BookOpen className="inline w-3 h-3 mr-1" />“{s.goal}”
            </div>

            <div className="mt-4 flex gap-2">
              <button
                onClick={() => run(s)}
                disabled={running === s.id}
                className="flex-1 flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40 text-sm disabled:opacity-50"
              >
                {running === s.id ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
                Run scenario
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function Status({ last, id }: { last: any; id: string }) {
  if (!last || last.id !== id) return null;
  if (last.status === "running") {
    return (
      <span className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-hap-purpleHi">
        <Loader2 className="w-3 h-3 animate-spin" /> running
      </span>
    );
  }
  if (last.status === "approval") {
    return (
      <span className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-hap-warning">
        <AlertTriangle className="w-3 h-3" /> awaits approval
      </span>
    );
  }
  if (last.status === "done") {
    return (
      <span className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-hap-success">
        <CheckCircle2 className="w-3 h-3" /> completed
      </span>
    );
  }
  return (
    <span className="flex items-center gap-1 text-[10px] uppercase tracking-wider text-hap-danger">
      <AlertTriangle className="w-3 h-3" /> error
    </span>
  );
}
