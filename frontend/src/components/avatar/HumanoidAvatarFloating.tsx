import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { motion } from "framer-motion";
import { Canvas } from "@react-three/fiber";
import { Mic, MicOff, Maximize2, Minimize2, X, Volume2, Bot, Radio, Send } from "lucide-react";
import { useAgentStore, type AvatarState } from "../../store/useAgentStore";
import { useVoice } from "../../voice/useVoice";
import { api } from "../../api/client";
import { getClientHints } from "../../api/clientHints";
import { HumanoidHead } from "./HumanoidHead";
import { useAvatarStateMachine } from "./useAvatarStateMachine";

type HumanoidAvatarFloatingProps = {
  /** True when hosted in the Electron always-on-top shell (small window). */
  embed?: boolean;
};

/** Outer shell width classes (3D-forward silhouette, not a sharp-edged window). */
function shellWidth(embed: boolean, expanded: boolean): string {
  if (embed) return "w-[min(260px,calc(100vw-16px))]";
  return expanded ? "w-[380px]" : "w-[300px]";
}

/** Viewport height for the Three.js stage — most of the widget is the robot. */
function stageHeight(embed: boolean, expanded: boolean): string {
  if (embed) return "min-h-[268px] h-[268px]";
  return expanded ? "min-h-[340px] h-[340px]" : "min-h-[260px] h-[260px]";
}

/** Electron frameless window: drag vs interactive hit targets. */
type ElectronChromeStyle = CSSProperties & { WebkitAppRegion?: "drag" | "no-drag" };

const EMBED_OUTER_DRAG: ElectronChromeStyle = { WebkitAppRegion: "drag" };
const EMBED_INNER_NO_DRAG: ElectronChromeStyle = { WebkitAppRegion: "no-drag" };

/** Short companion-style status line (ChatGPT pet–like copy). */
function companionHint(avatar: string, listening: boolean, speaking: boolean): string {
  if (listening) return "I'm listening…";
  if (speaking) return "Speaking…";
  if (avatar === "thinking") return "Thinking…";
  return "Here when you need me";
}

export function HumanoidAvatarFloating({ embed = false }: HumanoidAvatarFloatingProps) {
  const [open, setOpen] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const [typedGoal, setTypedGoal] = useState("");
  const [goalBusy, setGoalBusy] = useState(false);
  const [goalError, setGoalError] = useState<string | null>(null);
  const avatar = useAgentStore((s) => s.avatar);
  const emotion = useAgentStore((s) => s.emotion);
  const events = useAgentStore((s) => s.events);
  const lastSpokenRef = useRef<number>(0);

  const pushEvent = useAgentStore((s) => s.pushEvent);

  const sendGoal = useCallback(
    async (text: string) => {
      const t = text.trim();
      if (!t) return;
      setGoalError(null);
      setGoalBusy(true);
      try {
        const sess: any = await api("/api/agent/sessions", { method: "POST" });
        const out: any = await api(`/api/agent/sessions/${sess.session_id}/messages`, {
          method: "POST",
          body: JSON.stringify({
            goal: t,
            role: "engineer",
            client_hints: getClientHints(),
          }),
        });
        if (out.first_event && typeof out.first_event === "object" && "type" in out.first_event) {
          pushEvent(out.first_event);
        }
        setTypedGoal("");
      } catch (e) {
        setGoalError(e instanceof Error ? e.message : "Could not reach agent");
      } finally {
        setGoalBusy(false);
      }
    },
    [pushEvent],
  );

  const { supported, listening, speaking, transcript, start, stop, speak, provider, wakeWord } = useVoice(sendGoal);

  useAvatarStateMachine({ voiceSpeaking: speaking, voiceListening: listening });

  useEffect(() => {
    if (!supported) return;
    const now = Date.now();
    if (now - lastSpokenRef.current < 1500) return;
    const last = events[events.length - 1] as any;
    if (!last) return;
    if (last.type === "approval.requested") {
      speak(`Approval required. Risk score ${last.assessment.score}, level ${last.assessment.level}.`);
      lastSpokenRef.current = now;
    } else if (last.type === "task.completed") {
      speak("Task completed successfully.");
      lastSpokenRef.current = now;
    } else if (last.type === "task.failed") {
      speak("Task failed. Check the console.");
      lastSpokenRef.current = now;
    }
  }, [events, supported, speak]);

  if (!open && !embed) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-full bg-gradient-to-r from-hap-purple/45 to-hap-purple/20 border border-white/15 shadow-[0_10px_36px_rgba(243,112,33,0.35)] text-sm flex items-center gap-2 backdrop-blur-md text-white/95"
      >
        <Bot className="w-4 h-4 text-hap-purpleHi" /> Bring back HumynX
      </button>
    );
  }

  const pin = embed ? "bottom-0 right-0" : "bottom-5 right-5";
  const expandedUi = embed ? false : expanded;
  const companionBreathing =
    avatar === "idle" && !listening && !speaking;

  /** Frameless Electron shell: halo + robot only; drag the outer padding ring to move the window. */
  if (embed) {
    return (
      <div className={`fixed z-50 ${pin} flex items-end justify-end p-3`} style={EMBED_OUTER_DRAG}>
        <motion.div
          drag={false}
          dragMomentum={false}
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          style={EMBED_INNER_NO_DRAG}
          className={`${shellWidth(embed, expandedUi)} select-none [perspective:1100px]`}
        >
          <div className="relative flex flex-col items-center [transform-style:preserve-3d] [transform:rotateX(4deg)] origin-bottom shadow-[0_24px_60px_rgba(0,0,0,0.52),0_0_80px_rgba(243,112,33,0.14)]">
            <div
              className="pointer-events-none absolute -inset-x-8 -top-10 bottom-[38%] rounded-[100%] bg-[radial-gradient(ellipse_88%_72%_at_50%_40%,rgba(243,112,33,0.38)_0%,rgba(243,112,33,0.1)_40%,transparent_70%)] blur-[1px]"
              aria-hidden
            />
            <motion.div
              className={`relative w-full ${stageHeight(embed, expandedUi)} mx-auto`}
              animate={
                companionBreathing
                  ? { scale: [1, 1.018, 1], y: [0, -1.5, 0] }
                  : { scale: 1, y: 0 }
              }
              transition={{
                duration: 3.2,
                repeat: companionBreathing ? Infinity : 0,
                ease: "easeInOut",
              }}
            >
              <div
                role="button"
                tabIndex={0}
                onClick={() => {
                  if (!supported) return;
                  listening ? stop() : start();
                }}
                onKeyDown={(e) => {
                  if (!supported) return;
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    listening ? stop() : start();
                  }
                }}
                aria-label={
                  supported ? (listening ? "Stop listening" : "Tap to speak") : "Voice unavailable"
                }
                className="absolute inset-x-[4%] inset-y-0 cursor-pointer overflow-hidden [-webkit-clip-path:ellipse(72%_68%_at_50%_46%)] [clip-path:ellipse(72%_68%_at_50%_46%)] shadow-[inset_0_0_100px_rgba(0,0,0,0.55)] ring-1 ring-white/[0.08] outline-none focus-visible:ring-2 focus-visible:ring-hap-purple/60"
              >
                <div className="absolute inset-0 bg-gradient-to-b from-[#1e1530]/95 via-[#0c0816] to-[#040208]" />
                <Canvas
                  className="!absolute inset-0 h-full w-full touch-none"
                  camera={{ position: [0, -0.06, 4.15], fov: 34 }}
                  gl={{ antialias: true, alpha: true }}
                >
                  <HumanoidHead state={avatar} emotion={emotion} />
                </Canvas>
                {wakeWord && (
                  <div className="absolute top-[18%] left-1/2 -translate-x-1/2 flex items-center gap-1 text-[10px] uppercase tracking-wider px-2 py-1 rounded-full bg-hap-mint/15 border border-hap-mint/40 text-hap-mint animate-pulse z-10">
                    <Radio className="w-3 h-3" /> {wakeWord}
                  </div>
                )}
                <Waveform
                  listening={listening}
                  speaking={speaking}
                  idlePulse={companionBreathing}
                />
              </div>
            </motion.div>
            {goalError && (
              <p className="relative z-20 mt-1 max-w-full px-1 text-center text-[10px] text-red-300/95">
                {goalError}
              </p>
            )}
          </div>
        </motion.div>
      </div>
    );
  }

  return (
    <motion.div
      drag
      dragMomentum={false}
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      className={`fixed z-50 ${pin} ${shellWidth(embed, expandedUi)} select-none [perspective:1100px]`}
    >
      {/* Companion “pet” shell — soft halo, gentle tilt; ChatGPT-style buddy card */}
      <div className="relative flex flex-col items-center [transform-style:preserve-3d] [transform:rotateX(4deg)] origin-bottom shadow-[0_24px_60px_rgba(0,0,0,0.52),0_0_80px_rgba(243,112,33,0.14)]">
        <div
          className="pointer-events-none absolute -inset-x-8 -top-10 bottom-[38%] rounded-[100%] bg-[radial-gradient(ellipse_88%_72%_at_50%_40%,rgba(243,112,33,0.38)_0%,rgba(243,112,33,0.1)_40%,transparent_70%)] blur-[1px]"
          aria-hidden
        />

        {/* Compact header — name + companion hint + light chrome */}
        <div className="relative z-20 mb-1.5 flex w-full max-w-[min(100%,300px)] flex-col items-center gap-1">
          <div className="flex w-full items-center justify-between gap-2 rounded-2xl bg-black/45 px-2.5 py-1.5 backdrop-blur-xl border border-white/[0.09] shadow-[0_8px_32px_rgba(0,0,0,0.35)]">
            <div className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="text-[11px] font-semibold tracking-wide neon-text leading-none">HumynX</span>
              <span className="text-[10px] text-white/45 truncate">
                {companionHint(avatar, listening, speaking)}
              </span>
            </div>
            <div className="flex shrink-0 items-center gap-1">
              <span
                className={`text-[9px] tabular-nums px-2 py-0.5 rounded-full border ${stateBadge(avatar)}`}
                title="Activity"
              >
                {avatar === "idle" ? "ready" : avatar}
              </span>
              {emotion !== "neutral" && (
                <span className={`text-[9px] px-1.5 py-0.5 rounded-full ${emotionBadge(emotion)}`}>{emotion}</span>
              )}
              <button
                type="button"
                onClick={() => setExpanded((v) => !v)}
                className="p-1 rounded-full hover:bg-white/10 text-white/55"
                title={expandedUi ? "Smaller" : "Larger"}
              >
                {expandedUi ? <Minimize2 className="w-3.5 h-3.5" /> : <Maximize2 className="w-3.5 h-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1 rounded-full hover:bg-white/10 text-white/55"
                title="Minimize companion"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>

        {/* Elliptical portal — subtle idle “breath” like a desktop pet */}
        <motion.div
          className={`relative w-full ${stageHeight(embed, expandedUi)} mx-auto`}
          animate={
            companionBreathing
              ? { scale: [1, 1.018, 1], y: [0, -1.5, 0] }
              : { scale: 1, y: 0 }
          }
          transition={{
            duration: 3.2,
            repeat: companionBreathing ? Infinity : 0,
            ease: "easeInOut",
          }}
        >
          <div className="absolute inset-x-[4%] inset-y-0 overflow-hidden [-webkit-clip-path:ellipse(72%_68%_at_50%_46%)] [clip-path:ellipse(72%_68%_at_50%_46%)] shadow-[inset_0_0_100px_rgba(0,0,0,0.55)] ring-1 ring-white/[0.08]">
            <div className="absolute inset-0 bg-gradient-to-b from-[#1e1530]/95 via-[#0c0816] to-[#040208]" />
            <Canvas
              className="!absolute inset-0 h-full w-full touch-none"
              camera={{ position: [0, -0.06, 4.15], fov: 34 }}
              gl={{ antialias: true, alpha: true }}
            >
              <HumanoidHead state={avatar} emotion={emotion} />
            </Canvas>
            {wakeWord && (
              <div className="absolute top-[18%] left-1/2 -translate-x-1/2 flex items-center gap-1 text-[10px] uppercase tracking-wider px-2 py-1 rounded-full bg-hap-mint/15 border border-hap-mint/40 text-hap-mint animate-pulse z-10">
                <Radio className="w-3 h-3" /> {wakeWord}
              </div>
            )}
            <Waveform
              listening={listening}
              speaking={speaking}
              idlePulse={companionBreathing}
            />
            <div className="absolute bottom-[14%] right-[10%] text-[8px] uppercase tracking-wider px-1.5 py-0.5 rounded-md bg-black/40 border border-white/[0.07] text-white/35 opacity-80 hover:opacity-100 transition-opacity">
              {provider}
            </div>
          </div>
        </motion.div>

        {/* Voice dock — primary action reads like a pet interaction, not a toolbar */}
        <div className="relative z-10 -mt-5 flex w-full max-w-[min(100%,300px)] flex-col items-center gap-2 px-1 pb-1 pt-1">
          <p className="text-[10px] text-center text-white/35 px-2 leading-snug">
            {supported
              ? provider === "server"
                ? "Mic streams to server (STT). Tap to speak, tap again when done."
                : "Drag anywhere · Tap speak — browser speech recognition"
              : "Voice unavailable here — type a question or task below."}
          </p>
          <div className="flex w-full max-w-[min(100%,300px)] gap-1.5 px-0.5">
            <input
              type="text"
              value={typedGoal}
              onChange={(e) => setTypedGoal(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendGoal(typedGoal);
                }
              }}
              placeholder="Ask or type a task…"
              disabled={goalBusy}
              className="min-w-0 flex-1 rounded-full border border-white/12 bg-black/40 px-3 py-2 text-[11px] text-white/90 placeholder:text-white/30 outline-none focus:border-hap-purple/50 focus:ring-1 focus:ring-hap-purple/25 disabled:opacity-50"
            />
            <button
              type="button"
              onClick={() => void sendGoal(typedGoal)}
              disabled={goalBusy || !typedGoal.trim()}
              title="Send to agent"
              className="flex shrink-0 items-center justify-center rounded-full border border-hap-purple/40 bg-hap-purple/25 p-2 text-white/90 hover:bg-hap-purple/40 disabled:opacity-40 disabled:pointer-events-none"
            >
              <Send className="w-3.5 h-3.5" />
            </button>
          </div>
          {goalError && (
            <p className="w-full text-center text-[10px] text-red-300/95 px-2 leading-snug">{goalError}</p>
          )}
          <div className="flex flex-wrap items-center justify-center gap-2">
            <button
              type="button"
              onClick={() => (listening ? stop() : start())}
              disabled={!supported}
              title={
                supported
                  ? listening
                    ? "Stop and send transcript"
                    : "Start listening"
                  : "Voice not available in this environment"
              }
              className={`flex items-center gap-2 text-xs px-5 py-2.5 rounded-full border transition-all disabled:opacity-50 shadow-[0_10px_28px_rgba(243,112,33,0.22)] ${
                listening
                  ? "bg-hap-mint/18 border-hap-mint/45 text-hap-mint ring-1 ring-hap-mint/25"
                  : "bg-gradient-to-r from-hap-purple/35 to-hap-purple/20 backdrop-blur-md border-hap-purple/45 text-white hover:from-hap-purple/45 hover:to-hap-purple/30"
              }`}
            >
              {supported ? <Mic className="w-3.5 h-3.5" /> : <MicOff className="w-3.5 h-3.5" />}
              {listening ? "Listening…" : supported ? "Tap to speak" : "Voice n/a"}
            </button>
            <button
              type="button"
              onClick={() => speak("HumynX online. How can I help?")}
              disabled={!supported}
              className="flex items-center gap-1.5 text-[11px] px-3 py-2 rounded-full bg-white/[0.06] backdrop-blur-md border border-white/10 text-white/55 hover:text-white hover:bg-white/10 disabled:opacity-50"
            >
              <Volume2 className="w-3.5 h-3.5" /> Hello
            </button>
          </div>
          {transcript && (
            <div className="w-full rounded-2xl bg-black/35 px-3 py-2 text-[11px] text-white/65 backdrop-blur-sm font-mono text-center leading-snug shadow-inner">
              “{transcript}”
            </div>
          )}
        </div>
      </div>
    </motion.div>
  );
}

function Waveform({
  listening,
  speaking,
  idlePulse,
}: {
  listening: boolean;
  speaking: boolean;
  idlePulse?: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let raf = 0;
    const tick = () => {
      const el = ref.current;
      if (el) {
        const t = performance.now() / 80;
        const bars = el.children;
        const amplitude = listening ? 22 : speaking ? 14 : idlePulse ? 7 : 0;
        const dim = amplitude > 0 ? "0.88" : "0.22";
        for (let i = 0; i < bars.length; i++) {
          const bar = bars[i] as HTMLDivElement;
          const h = 4 + (amplitude > 0 ? Math.abs(Math.sin(t + i * 0.28)) * amplitude : 0);
          bar.style.height = `${h}px`;
          bar.style.opacity = dim;
        }
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [listening, speaking, idlePulse]);

  return (
    <div ref={ref} className="absolute bottom-[4.25rem] left-1/2 -translate-x-1/2 flex gap-1 items-end z-10">
      {Array.from({ length: 24 }).map((_, i) => (
        <div
          key={i}
          className="w-[3px] rounded-full bg-gradient-to-t from-hap-purple/80 to-hap-purpleHi"
          style={{ height: 4, transition: "height 60ms linear" }}
        />
      ))}
    </div>
  );
}

function stateBadge(state: AvatarState): string {
  if (state === "speaking") return "bg-hap-purple/25 border border-hap-purple/45 text-hap-purpleHi";
  if (state === "listening") return "bg-hap-mint/15 border border-hap-mint/40 text-hap-mint";
  if (state === "thinking") return "bg-amber-500/15 border border-amber-500/35 text-amber-300";
  return "bg-white/[0.06] border border-white/12 text-white/55";
}

function emotionBadge(emotion: string): string {
  if (emotion === "happy") return "bg-emerald-500/15 border border-emerald-500/35 text-emerald-300";
  if (emotion === "concerned") return "bg-red-500/15 border border-red-500/35 text-red-300";
  if (emotion === "focused") return "bg-blue-500/15 border border-blue-500/35 text-blue-300";
  return "bg-white/[0.06] border border-white/12 text-white/55";
}
