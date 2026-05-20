import { useEffect, useRef, useState } from "react";
import { Send, Loader2 } from "lucide-react";
import { api, apiBase, getToken } from "../api/client";
import { getClientHints } from "../api/clientHints";
import { useAgentStore } from "../store/useAgentStore";
import { normalizeSseNewlines, parseSseDataJson, splitSseEvents } from "../utils/sseParse";

const ROLES = [
  "engineer", "qa", "devops", "scrum_master",
  "architect", "support", "hr", "pm", "assistant",
] as const;

const SAMPLES = [
  { label: "Read repo", text: "Read the payments-svc repo and summarize its architecture." },
  { label: "Run tests", text: "Run the regression suite and surface failures." },
  { label: "Risky deploy", text: "Delete the failing pod in prod and redeploy." },
  { label: "Sprint summary", text: "Generate a sprint summary for sprint 42." },
];

const CHAT_SAMPLES = [
  { label: "Explain HAP", text: "In two short paragraphs: what are the main services in HumynX and what does the agent do?" },
  { label: "Docker tip", text: "How do I mount the Docker socket into a container on Windows with Docker Desktop?" },
  { label: "K8s basics", text: "What is the difference between a Deployment and a StatefulSet?" },
  { label: "GitHub repo", text: "Read https://github.com/microsoft/vscode and summarize its architecture at a high level." },
];

/** Chat = LLM + read-only hints only; mutating tools (Jira write, shell, k8s apply) require Agent task. */
function chatMessageLooksLikeQuestion(raw: string): boolean {
  const low = raw.trim().toLowerCase();
  return (
    /^how\s+(do|to|can|would|is)\b/.test(low) ||
    /^(what|why|when|where|who)\b/.test(low) ||
    /^(explain|describe)\b/.test(low) ||
    /^can you explain\b/.test(low)
  );
}

function chatMessageNeedsAgentTask(raw: string): boolean {
  if (chatMessageLooksLikeQuestion(raw)) return false;
  const s = raw.trim().toLowerCase();
  if (s.length < 10) return false;
  if (/\bconnector\s*:\s*jira\.write\b/i.test(raw)) return true;
  const jiraCreate =
    /\b(create|add|file|submit|raise|log|open)\s+(?:an?\s+)?(?:new\s+)?(?:jira\s+)?(ticket|issue|story|task|bug)\b/.test(
      s,
    ) ||
    /\bcreate\s+(?:an?\s+)?(?:new\s+)?issue\b/.test(s) ||
    (/\bjira\b/.test(s) &&
      /\b(create|add|file|submit|new|put)\b/.test(s) &&
      /\b(ticket|issue|story|task|bug|backlog)\b/.test(s));
  const k8sOrTf =
    /\b(kubectl|terraform|helm)\s+(apply|delete|patch|replace|create|scale|rollback)\b/.test(s);
  return Boolean(jiraCreate || k8sOrTf);
}

type ChatTurn = { role: "user" | "assistant"; text: string };

function roleSystemPrompt(role: (typeof ROLES)[number]): string {
  const base =
    "You are HumynX, a concise technical copilot inside the Humanoid Agent Platform. " +
    "Answer clearly; use bullets when helpful. If you lack platform-specific facts, say so and suggest what to check.";
  const byRole: Partial<Record<(typeof ROLES)[number], string>> = {
    engineer: " Focus on software design, code, and repos.",
    devops: " Focus on Docker, Kubernetes, CI/CD, and observability.",
    architect: " Focus on architecture tradeoffs and high-level diagrams in words.",
    qa: " Focus on testing strategy and quality.",
    support: " Focus on troubleshooting and cautious operational steps.",
    scrum_master: " Focus on process, sprints, and communication.",
    pm: " Focus on products, requirements, and prioritization.",
    hr: " Stay policy-safe; refuse sensitive HR/legal specifics.",
    assistant: " Stay general-purpose and neutral.",
  };
  return base + (byRole[role] ?? "");
}

async function streamLlmAnswer(
  messages: { role: string; content: string }[],
  signal: AbortSignal,
  onChunk: (t: string) => void,
): Promise<void> {
  const resp = await fetch(`${apiBase}/api/agent/llm/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${getToken()}`,
      Accept: "text/event-stream",
    },
    body: JSON.stringify({ messages, json_mode: false, chat_live_hints: true }),
    signal,
  });
  if (!resp.ok || !resp.body) {
    throw new Error(`LLM HTTP ${resp.status}`);
  }
  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (value) {
      buf = normalizeSseNewlines(buf + decoder.decode(value, { stream: true }));
      const { events, rest } = splitSseEvents(buf);
      buf = rest;
      for (const ev of events) {
        const payload = parseSseDataJson(ev) as {
          kind?: string;
          text?: string;
          detail?: string;
        } | null;
        if (!payload) continue;
        if (payload.kind === "text" && payload.text) {
          onChunk(payload.text);
        } else if (payload.kind === "error" || payload.detail != null) {
          const d = payload.detail;
          const msg =
            typeof d === "string"
              ? d
              : d !== undefined
                ? JSON.stringify(d)
                : "unknown";
          if (msg && msg !== "{}") onChunk(`\n[error] ${msg}\n`);
        }
      }
    }
    if (done) break;
  }
  if (buf.trim()) {
    const tail = parseSseDataJson(buf);
    if (tail) {
      const payload = tail as { kind?: string; text?: string; detail?: string };
      if (payload.kind === "text" && payload.text) onChunk(payload.text);
      else if (payload.kind === "error" || payload.detail != null) {
        const d = payload.detail;
        const msg = typeof d === "string" ? d : d !== undefined ? JSON.stringify(d) : "unknown";
        if (msg && msg !== "{}") onChunk(`\n[error] ${msg}\n`);
      }
    }
  }
}

export function LiveAgentConsole() {
  const events = useAgentStore((s) => s.events);
  const connected = useAgentStore((s) => s.connected);
  const pushEvent = useAgentStore((s) => s.pushEvent);
  const [consoleMode, setConsoleMode] = useState<"chat" | "task">("chat");
  const [goal, setGoal] = useState(CHAT_SAMPLES[0].text);
  const [role, setRole] = useState<(typeof ROLES)[number]>("devops");
  const [requireUserApproval, setRequireUserApproval] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [taskKickoff, setTaskKickoff] = useState<string | null>(null);
  const [chatHistory, setChatHistory] = useState<ChatTurn[]>([]);
  const streamAbortRef = useRef<AbortController | null>(null);
  const taskLogEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => streamAbortRef.current?.abort();
  }, []);

  useEffect(() => {
    if (consoleMode !== "task") return;
    taskLogEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [events.length, consoleMode]);

  async function submitChat() {
    const text = goal.trim();
    if (!text || running) return;
    if (chatMessageNeedsAgentTask(text)) {
      setError(null);
      setChatHistory((h) => [...h, { role: "user", text }]);
      setChatHistory((h) => [
        ...h,
        {
          role: "assistant",
          text:
            "**That needs Agent task.** Chat only streams the language model (plus optional read-only hints such as Docker list or GitHub repo metadata). It never runs **Jira create**, shell commands, or other mutating connectors.\n\n" +
            "Switching you to **Agent task** with the same goal in the box — click **Run** when ready (enable approvals if you want).",
        },
      ]);
      setGoal(text);
      setConsoleMode("task");
      return;
    }
    streamAbortRef.current?.abort();
    const ctrl = new AbortController();
    streamAbortRef.current = ctrl;
    setRunning(true);
    setError(null);
    setChatHistory((h) => [...h, { role: "user", text }]);
    setGoal("");
    let assistant = "";
    setChatHistory((h) => [...h, { role: "assistant", text: "" }]);

    const prior = [...chatHistory, { role: "user" as const, text }]
      .slice(-10)
      .map((t) => ({ role: t.role, content: t.text }));

    const messages = [{ role: "system", content: roleSystemPrompt(role) }, ...prior];

    try {
      await streamLlmAnswer(messages, ctrl.signal, (chunk) => {
        assistant += chunk;
        setChatHistory((h) => {
          const next = h.slice();
          const last = next[next.length - 1];
          if (last?.role === "assistant") next[next.length - 1] = { role: "assistant", text: assistant };
          return next;
        });
      });
    } catch (e: any) {
      if (e.name === "AbortError") {
        assistant += "\n[cancelled]";
      } else {
        const msg = e.message ?? String(e);
        setError(msg);
        assistant += (assistant ? "\n\n" : "") + `[failed] ${msg}`;
      }
      setChatHistory((h) => {
        const next = h.slice();
        const last = next[next.length - 1];
        if (last?.role === "assistant") next[next.length - 1] = { role: "assistant", text: assistant };
        return next;
      });
    } finally {
      streamAbortRef.current = null;
      setRunning(false);
      setChatHistory((h) => {
        const next = h.slice();
        const last = next[next.length - 1];
        if (last?.role === "assistant" && !(last.text || "").trim()) {
          next[next.length - 1] = {
            role: "assistant",
            text: "[No response text]\n\nIf your key is set but Chat is still empty: (1) No quotes/spaces around values in `infrastructure/docker/.env`. (2) Prefer `LLM_DEFAULT_PROVIDER=openrouter` when only OpenRouter is configured. (3) Confirm the running container sees the key (e.g. `docker compose exec agent-service env | findstr OPENROUTER` on Windows, or `grep OPENROUTER`). (4) Recreate: `docker compose up -d agent-service --force-recreate`. (5) In DevTools → Network → `llm/stream`, check for `[error]` lines or an empty stream.",
          };
        }
        return next;
      });
    }
  }

  async function submitTask() {
    if (!goal.trim() || running) return;
    setRunning(true);
    setError(null);
    setTaskKickoff(null);
    const goalSnapshot = goal.trim();
    try {
      const sess = await api<{ session_id: string }>("/api/agent/sessions", { method: "POST" });
      const out = await api<{
        status: string;
        session_id: string;
        first_event?: Record<string, unknown> | null;
      }>(`/api/agent/sessions/${sess.session_id}/messages`, {
        method: "POST",
        body: JSON.stringify({
          goal: goalSnapshot,
          role,
          require_user_approval: requireUserApproval,
          client_hints: getClientHints(),
        }),
      });
      if (out.first_event && typeof out.first_event === "object" && "type" in out.first_event) {
        pushEvent(out.first_event as any);
      }
      setGoal("");
      setTaskKickoff(
        "Task started — first events appear above; later steps still stream over realtime when connected.",
      );
      window.setTimeout(() => setTaskKickoff((m) => (m?.startsWith("Task started") ? null : m)), 12_000);
    } catch (e: any) {
      setError(e.message || "agent start failed");
    } finally {
      setRunning(false);
    }
  }

  async function submit() {
    if (consoleMode === "chat") await submitChat();
    else await submitTask();
  }

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 h-[calc(100vh-140px)]">
      <div className="glass rounded-2xl p-4 lg:col-span-2 flex flex-col">
        <div className="flex items-center justify-between mb-2 flex-wrap gap-2">
          <div className="text-sm font-medium">Conversation</div>
          <div className="flex items-center gap-2 flex-wrap">
            <div className="flex rounded-lg border border-white/15 p-0.5 bg-black/20 text-[11px]">
              <button
                type="button"
                onClick={() => setConsoleMode("chat")}
                className={`px-2.5 py-1 rounded-md transition ${consoleMode === "chat" ? "bg-hap-purple/40 text-white" : "text-white/55 hover:text-white/80"}`}
              >
                Chat
              </button>
              <button
                type="button"
                onClick={() => setConsoleMode("task")}
                className={`px-2.5 py-1 rounded-md transition ${consoleMode === "task" ? "bg-hap-purple/40 text-white" : "text-white/55 hover:text-white/80"}`}
              >
                Agent task
              </button>
            </div>
            <div className="flex items-center gap-2 text-xs">
              <span className={`w-2 h-2 rounded-full ${connected ? "bg-hap-success" : "bg-hap-danger"}`} />
              <span className="text-white/60">{connected ? "realtime connected" : "disconnected"}</span>
            </div>
          </div>
        </div>
        {consoleMode === "task" && !connected && (
          <div className="mb-3 text-[11px] text-amber-200/90 bg-amber-500/10 border border-amber-500/25 rounded-lg px-3 py-2">
            Realtime is offline — task progress will not appear until the WebSocket reaches your API
            gateway (same origin as REST; check firewall / URL mismatch).
          </div>
        )}
        {consoleMode === "chat" && (
          <div className="mb-3 text-[11px] text-white/50 bg-white/5 border border-white/10 rounded-lg px-3 py-2 leading-relaxed">
            <span className="text-white/70 font-medium">Chat</span>
            {" "}answers from your configured LLM (same stack as LLM Ops); add API keys in{" "}
            <code className="text-hap-purpleHi/90">.env</code>
            {" "}for fuller replies.{" "}
            Certain list/count questions also pull <span className="text-white/65">live read-only</span> snapshots
            before the model answers: <code className="text-hap-purpleHi/90">docker ps</code> via{" "}
            <code className="text-hap-purpleHi/90">execution:docker.read</code>
            {", "}
            visible GitHub repos via <code className="text-hap-purpleHi/90">connector:github.read</code>
            {", "}
            <span className="text-white/65">repo README + tree</span> for architecture-style questions when you name{" "}
            <code className="text-hap-purpleHi/90">owner/repo</code> or paste a <code className="text-hap-purpleHi/90">github.com/…</code> URL
            {", "}
            and desktop bridge <code className="text-hap-purpleHi/90">/healthz</code> via{" "}
            <code className="text-hap-purpleHi/90">connector:desktop.read</code>
            {" "}(grant on your role — see developer/devops presets).{" "}
            <span className="text-white/70">Creating or updating Jira issues, running shells, or applying infra changes</span>{" "}
            only runs under <strong className="text-white/85">Agent task</strong> (planner + tools + approvals) — not in Chat.
          </div>
        )}

        <div className="flex flex-wrap gap-1 mb-3">
          {(consoleMode === "chat" ? CHAT_SAMPLES : SAMPLES).map((s) => (
            <button
              key={s.label}
              onClick={() => setGoal(s.text)}
              className="text-[11px] px-2 py-1 rounded border border-white/10 bg-white/5 hover:bg-white/10"
            >
              {s.label}
            </button>
          ))}
        </div>
        {consoleMode === "task" ? (
          <p className="text-[10px] text-white/40 mb-2 leading-relaxed">
            Answers from tools and shell steps appear under each{" "}
            <span className="text-hap-success/90">[step.completed]</span> block (stdout / stderr), not as a separate chat bubble.
          </p>
        ) : null}

        <div className={`flex-1 overflow-auto scrollbar-thin space-y-2 text-xs ${consoleMode === "task" ? "font-mono" : ""}`}>
          {consoleMode === "chat" ? (
            <>
              {chatHistory.length === 0 && (
                <div className="text-white/40 italic prose-invert px-1">
                  Ask anything — HumynX replies here. Use <strong>Agent task</strong> to run plans, tools, and approvals.
                </div>
              )}
              {chatHistory.map((turn, i) => (
                <div
                  key={i}
                  className={`rounded-xl px-3 py-2 max-w-[96%] ${
                    turn.role === "user"
                      ? "ml-auto bg-hap-purple/20 border border-hap-purple/35 text-white/90"
                      : "mr-auto bg-black/30 border border-white/10 text-white/85 whitespace-pre-wrap"
                  }`}
                >
                  {turn.role === "user" ? (
                    <div className="text-[10px] uppercase tracking-wide text-white/45 mb-1">You</div>
                  ) : (
                    <div className="text-[10px] uppercase tracking-wide text-hap-success/80 mb-1">HumynX</div>
                  )}
                  <div>{turn.text || (running && turn.role === "assistant" ? "…" : "")}</div>
                </div>
              ))}
            </>
          ) : (
            <>
              {events.length === 0 && (
                <div className="text-white/40 italic">No events yet — submit a goal to drive HumynX.</div>
              )}
              {events.map((e, i) => (
                <EventLine key={i} e={e} />
              ))}
              <div ref={taskLogEndRef} aria-hidden />
            </>
          )}
        </div>

        {error && (
          <div className="mt-2 text-xs text-hap-danger border border-hap-danger/40 rounded-lg p-2 bg-hap-danger/5">
            {error}
          </div>
        )}
        {consoleMode === "task" && taskKickoff && (
          <div className="mt-2 text-[11px] text-emerald-200/90 border border-emerald-500/30 rounded-lg p-2 bg-emerald-500/10">
            {taskKickoff}
          </div>
        )}

        <div className="mt-3 flex flex-col gap-2">
          {consoleMode === "task" && (
            <label className="flex items-start gap-2.5 text-[11px] text-white/70 cursor-pointer select-none leading-snug">
              <input
                type="checkbox"
                className="mt-0.5 rounded border-white/25 bg-white/5 text-hap-purple focus:ring-hap-purple/40"
                checked={requireUserApproval}
                onChange={(e) => setRequireUserApproval(e.target.checked)}
              />
              <span>
                <span className="text-white/85 font-medium">Require my approval</span>
                <span className="text-white/45">
                  {" "}
                  — HumynX will pause for your approval on every step. Leave off to allow safe/auto-approved steps to run immediately.
                </span>
              </span>
            </label>
          )}
          <div className="flex gap-2 flex-wrap">
          <select
            value={role}
            onChange={(e) => setRole(e.target.value as any)}
            className="bg-white/5 border border-white/10 rounded-lg px-2 py-2 text-xs"
            title="Role shapes the chat system prompt or the task agent persona"
          >
            {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <input
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void submit();
              }
            }}
            className="flex-1 min-w-[200px] bg-white/5 border border-white/10 rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-hap-purple/60"
            placeholder={
              consoleMode === "chat"
                ? "Ask a question…"
                : "Describe a task for tools and approvals…"
            }
          />
          <button
            type="button"
            onClick={() => void submit()}
            disabled={running || !goal.trim()}
            className="px-4 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/50 text-sm hover:bg-hap-purple/40 flex items-center gap-2 disabled:opacity-60"
          >
            {running ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
            {consoleMode === "chat" ? "Send" : "Run"}
          </button>
          </div>
        </div>
      </div>

      <div className="glass rounded-2xl p-4 flex flex-col">
        <div className="text-sm font-medium mb-2 flex items-center justify-between gap-2">
          Risk timeline
          {consoleMode === "chat" && (
            <span className="text-[10px] font-normal text-white/35">tasks only</span>
          )}
        </div>
        <div className="flex-1 overflow-auto scrollbar-thin space-y-2 text-xs">
          {events.filter((e) => e.type === "step.classified").slice(-12).map((e: any, i) => (
            <div
              key={i}
              className={`rounded-lg p-2 border ${
                e.assessment.level === "irreversible" ? "border-hap-danger/40 bg-hap-danger/5" :
                e.assessment.level === "destructive" ? "border-hap-warning/40 bg-hap-warning/5" :
                e.assessment.level === "caution"     ? "border-hap-warning/30 bg-hap-warning/5" :
                                                       "border-hap-success/30 bg-hap-success/5"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-mono">step #{e.idx}</span>
                <span className="uppercase tracking-wider">{e.assessment.level} · {e.assessment.score}</span>
              </div>
              <div className="mt-1 text-white/70 truncate">{e.assessment.reasons?.[0]}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function EventLine({ e }: { e: any }) {
  const tag = e.type;
  const tone =
    tag.startsWith("approval") ? "text-hap-warning" :
    tag.startsWith("step.failed") || tag === "task.failed" ? "text-hap-danger" :
    tag.startsWith("task.completed") || tag === "step.completed" ? "text-hap-success" :
    "text-hap-purpleHi";
  return (
    <div className="space-y-1 min-w-0">
      <div className="flex gap-2 min-w-0">
        <span className={`shrink-0 ${tone}`}>[{tag}]</span>
        <span className="text-white/70 break-words flex-1 min-w-0">{summarize(e)}</span>
      </div>
      <StepOutcomePanel e={e} />
    </div>
  );
}

/** Renders stdout/stderr (and similar) so shell answers are visible — not just “#0 ok”. */
function StepOutcomePanel({ e }: { e: any }) {
  if (e.type === "step.completed" && e.result && typeof e.result === "object") {
    const r = e.result as Record<string, unknown>;
    const outline = typeof r.outline === "string" ? r.outline : "";
    if (outline.trim()) {
      return (
        <div className="ml-0 sm:ml-4 pl-2 border-l border-emerald-500/25 space-y-1.5 text-[11px]">
          <div className="text-[10px] uppercase tracking-wide text-emerald-200/75">outline</div>
          <pre className="whitespace-pre-wrap break-words text-white/88 bg-black/35 rounded-md px-2 py-1.5 max-h-96 overflow-y-auto scrollbar-thin">
            {outline.trimEnd()}
          </pre>
        </div>
      );
    }
    const stdout = typeof r.stdout === "string" ? r.stdout : "";
    const stderr = typeof r.stderr === "string" ? r.stderr : "";
    const detail = typeof r.detail === "string" ? r.detail : "";
    const exitCode = r.exit_code;
    if (!stdout.trim() && !stderr.trim() && !detail) {
      const cap = typeof r.capability === "string" ? r.capability : "";
      if (!cap.startsWith("execution:shell.")) return null;
    }
    return (
      <div className="ml-0 sm:ml-4 pl-2 border-l border-white/10 space-y-1.5 text-[11px]">
        {exitCode !== undefined && exitCode !== null && (
          <div className="text-white/45 text-[10px] uppercase tracking-wide">exit {String(exitCode)}</div>
        )}
        {stdout.trim() ? (
          <pre className="whitespace-pre-wrap break-words text-white/85 bg-black/35 rounded-md px-2 py-1.5 max-h-48 overflow-y-auto scrollbar-thin">
            {stdout.trimEnd()}
          </pre>
        ) : null}
        {stderr.trim() ? (
          <pre className="whitespace-pre-wrap break-words text-amber-200/90 bg-amber-950/30 rounded-md px-2 py-1.5 max-h-32 overflow-y-auto scrollbar-thin">
            {stderr.trimEnd()}
          </pre>
        ) : null}
        {!stdout.trim() && !stderr.trim() && detail ? (
          <div className="text-white/55 italic">{detail}</div>
        ) : null}
      </div>
    );
  }
  if (e.type === "step.failed") {
    const msg = typeof e.reason === "string" ? e.reason : "";
    const r = e.result && typeof e.result === "object" ? (e.result as Record<string, unknown>) : null;
    const err = r && typeof r.error === "string" ? r.error.trim() : "";
    const primary = msg.trim() || err;
    const meta =
      r &&
      [r.live, r.mock, r.project, r.key].some((x) => x !== undefined && x !== null && x !== "")
        ? JSON.stringify(
            {
              live: r.live,
              mock: r.mock,
              project: r.project,
              key: r.key,
              summary: typeof r.summary === "string" ? (r.summary as string).slice(0, 200) : r.summary,
            },
            null,
            0,
          )
        : "";
    if (!primary && !meta) return null;
    return (
      <div className="ml-0 sm:ml-4 pl-2 border-l border-red-500/25 space-y-1.5 text-[11px]">
        {primary ? (
          <pre className="whitespace-pre-wrap break-words text-red-200/90 bg-red-950/20 rounded-md px-2 py-1.5 max-h-48 overflow-y-auto">
            {primary}
          </pre>
        ) : null}
        {meta ? (
          <pre className="whitespace-pre-wrap break-words text-white/55 bg-black/30 rounded-md px-2 py-1.5 max-h-32 overflow-y-auto">
            {meta}
          </pre>
        ) : null}
      </div>
    );
  }
  return null;
}

function summarize(e: any): string {
  switch (e.type) {
    case "ready":             return `connected as ${e.user_id}`;
    case "task.created":      return `task ${e.task_id?.slice(0, 8)} role=${e.role}`;
    case "plan.ready":        return `${e.steps?.length} steps`;
    case "step.started":      return `#${e.idx} ${e.step?.action}`;
    case "step.classified":   return `#${e.idx} ${e.assessment?.level}/${e.assessment?.score}`;
    case "step.completed":    return `#${e.idx} ok${peekResultSummary(e.result)}`;
    case "step.failed":       return `#${e.idx} ${e.reason}`;
    case "approval.requested":return `${e.capability} score=${e.assessment?.score}`;
    case "approval.decided":  return `${e.approval_id?.slice(0,8)} → ${e.decision}`;
    case "task.completed":    return `task ${e.task_id?.slice(0,8)} done`;
    case "task.failed":       return `task ${e.task_id?.slice(0, 8)} failed${e.reason ? `: ${e.reason}` : ""}`;
    default:                  return JSON.stringify(e).slice(0, 200);
  }
}

/** One-line hint in the summary row (full text is in StepOutcomePanel). */
function peekResultSummary(result: unknown): string {
  if (!result || typeof result !== "object") return "";
  const r = result as Record<string, unknown>;
  const outline = typeof r.outline === "string" ? r.outline.trim() : "";
  if (outline) {
    const line = outline.split(/\r?\n/).find((l) => l.trim()) ?? outline;
    const normalized = line.replace(/\s+/g, " ").slice(0, 100);
    return normalized ? ` · ${normalized}${line.length > 100 ? "…" : ""}` : "";
  }
  const out = typeof r.stdout === "string" ? r.stdout.trim() : "";
  if (out) {
    const line = out.split(/\r?\n/).find((l) => l.trim()) ?? "";
    const normalized = line.replace(/\s+/g, " ");
    const clipped = normalized.slice(0, 100);
    return clipped ? ` · ${clipped}${normalized.length > 100 ? "…" : ""}` : "";
  }
  const err = typeof r.stderr === "string" ? r.stderr.trim() : "";
  if (err) {
    const normalized = err.replace(/\s+/g, " ");
    const clipped = normalized.slice(0, 80);
    return clipped ? ` · (stderr) ${clipped}${normalized.length > 80 ? "…" : ""}` : "";
  }
  return "";
}
