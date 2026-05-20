import { useState, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ChevronRight, ChevronLeft, X, Sparkles, BookOpen } from "lucide-react";

const STEPS = [
  {
    title: "Welcome to HumynX",
    body: "Humanoid AI Operating Agent. Listens, plans, executes — safely. This 60-second tour shows you everything.",
    cta: "Start tour",
  },
  {
    title: "1 · Live Agent Console",
    body: "Type or speak a goal. The agent (LLM-driven) plans a sequence of actions. Every action is risk-classified before it runs.",
    where: "/console",
  },
  {
    title: "2 · Scenario library",
    body: "One-click demos that exercise every part of the platform — auto-execute, single-approval, two-person, RAG, connectors.",
    where: "/scenarios",
  },
  {
    title: "3 · Approvals + hold-to-confirm",
    body: "Risky actions pause the agent and pop a modal. Irreversible operations require press-and-hold to approve. Switch user (top bar) to test the two-person flow.",
    where: "/approvals",
  },
  {
    title: "4 · Memory (RAG)",
    body: "Every successful task is memorialized in pgvector. Subsequent goals retrieve them via semantic search.",
    where: "/memory",
  },
  {
    title: "5 · Plugins & connectors",
    body: "GitHub, Jira, Slack, Kubernetes adapters. Auto-detect creds at startup; without keys they return realistic mock data so demos still flow.",
    where: "/plugins",
  },
  {
    title: "6 · RBAC editor",
    body: "Live capability matrix. Toggle a permission, click Save, role updates instantly. Try it as alice/admin.",
    where: "/rbac",
  },
  {
    title: "7 · Audit chain verifier",
    body: "Every notable event is hash-chained. Click 'Tamper an event' then 'Verify integrity' to see the chain detect the break.",
    where: "/audit",
  },
  {
    title: "8 · Incident Command",
    body: "Live fleet snapshot + the big red kill switch. Aborts every running task and rejects every pending approval.",
    where: "/incident",
  },
  {
    title: "9 · The avatar",
    body: "Drag the floating humanoid anywhere. Tap the mic to speak. The avatar narrates approvals and outcomes via TTS.",
  },
];

const KEY = "hap.tour.seen";

export function Tour() {
  const [open, setOpen] = useState(false);
  const [idx, setIdx] = useState(0);

  useEffect(() => {
    const seen = localStorage.getItem(KEY);
    if (!seen) setOpen(true);
  }, []);

  function close() {
    localStorage.setItem(KEY, "1");
    setOpen(false);
  }

  function reset() {
    localStorage.removeItem(KEY);
    setIdx(0);
    setOpen(true);
  }

  // Hook the help button into the page even when tour is closed.
  useEffect(() => {
    (window as any).hapStartTour = reset;
  }, []);

  const step = STEPS[idx];

  return (
    <>
      {/* Floating help button always present */}
      <button
        onClick={reset}
        title="Take the tour"
        className="fixed bottom-5 left-5 z-40 flex items-center gap-2 px-3 py-2 rounded-full glass shadow-hap-glow text-xs hover:bg-white/5"
      >
        <BookOpen className="w-3.5 h-3.5" /> Tour
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            className="fixed inset-0 z-[90] grid place-items-center bg-black/60 backdrop-blur-sm"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          >
            <motion.div
              initial={{ scale: 0.9, opacity: 0, y: 20 }}
              animate={{ scale: 1, opacity: 1, y: 0 }}
              exit={{ scale: 0.95, opacity: 0 }}
              transition={{ type: "spring", stiffness: 300, damping: 28 }}
              className="glass rounded-2xl shadow-hap-glow w-[min(560px,92vw)] overflow-hidden"
            >
              <div className="px-5 py-3 border-b border-white/10 flex items-center justify-between">
                <div className="flex items-center gap-2 neon-text font-semibold">
                  <Sparkles className="w-4 h-4" />
                  HumynX guided tour
                </div>
                <button onClick={close} className="p-1 rounded hover:bg-white/10 text-white/70">
                  <X className="w-4 h-4" />
                </button>
              </div>
              <div className="p-6 min-h-[160px]">
                <div className="text-xl font-semibold">{step.title}</div>
                <p className="text-sm text-white/70 mt-2 leading-relaxed">{step.body}</p>
                {step.where && (
                  <div className="mt-3 text-xs">
                    <a href={`#${step.where}`} onClick={() => { window.location.hash = ""; window.location.pathname = step.where!; }}
                       className="text-hap-mint underline">
                      Take me there →
                    </a>
                  </div>
                )}
              </div>
              <div className="px-5 py-3 border-t border-white/10 flex items-center justify-between">
                <div className="flex gap-1">
                  {STEPS.map((_, i) => (
                    <span key={i} className={`w-1.5 h-1.5 rounded-full ${i === idx ? "bg-hap-purpleHi" : "bg-white/20"}`} />
                  ))}
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => setIdx((i) => Math.max(0, i - 1))}
                    disabled={idx === 0}
                    className="px-3 py-1.5 rounded text-xs border border-white/10 hover:bg-white/5 disabled:opacity-40 flex items-center gap-1"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" /> Back
                  </button>
                  {idx < STEPS.length - 1 ? (
                    <button
                      onClick={() => setIdx((i) => i + 1)}
                      className="px-3 py-1.5 rounded text-xs bg-hap-purple/30 border border-hap-purple/50 hover:bg-hap-purple/40 flex items-center gap-1"
                    >
                      Next <ChevronRight className="w-3.5 h-3.5" />
                    </button>
                  ) : (
                    <button
                      onClick={close}
                      className="px-3 py-1.5 rounded text-xs bg-hap-success/20 border border-hap-success/40 hover:bg-hap-success/30"
                    >
                      Got it
                    </button>
                  )}
                </div>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
