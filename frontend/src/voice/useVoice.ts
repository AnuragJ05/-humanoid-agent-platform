import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAgentStore } from "../store/useAgentStore";
import { lipSync } from "../components/avatar/lipsync";
import { useServerVoice } from "./useServerVoice";

/**
 * Voice loop selector. `VITE_VOICE_PROVIDER`:
 *
 *   "browser" — Web Speech API STT + speechSynthesis TTS when available.
 *               In Electron, Web Speech STT is usually missing; we **fall back**
 *               to server mic+WS STT when `getUserMedia` exists (same as prod).
 *   "server"  — Always server STT/TTS (`/api/voice/ws/*`).
 *   "auto"    — Prefer browser STT if present, else server if mic available.
 *
 * Both implementations drive the same `idle | listening | speaking` avatar
 * state machine and the lip-sync engine.
 */

type VoiceAPI = {
  supported: boolean;
  listening: boolean;
  speaking: boolean;
  transcript: string;
  wakeWord?: string | null;
  provider: "browser" | "server";
  start: () => void | Promise<void>;
  stop: () => void;
  speak: (text: string, opts?: { voice?: string; rate?: number; speed?: number }) => void | Promise<void>;
};

function pickServerVoice(): boolean {
  if (typeof window === "undefined") return false;
  const env = String((import.meta as any).env?.VITE_VOICE_PROVIDER ?? "browser").toLowerCase();
  const hasSR = !!((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);
  const hasMedia = !!navigator.mediaDevices?.getUserMedia;
  if (env === "server") return true;
  if (env === "auto") {
    if (hasSR) return false;
    return hasMedia;
  }
  // "browser" (default): native STT when possible; Electron / unsupported → server
  if (env === "browser") {
    if (hasSR) return false;
    return hasMedia;
  }
  return false;
}

export function useVoice(onFinal?: (text: string) => void): VoiceAPI {
  const server = useMemo(() => pickServerVoice(), []);
  const sv = useServerVoice(server ? onFinal : undefined, server);
  const bv = useBrowserVoice(!server ? onFinal : undefined, !server);

  const serverApi = useMemo<VoiceAPI>(
    () => ({
      supported: sv.supported,
      listening: sv.listening,
      speaking: sv.speaking,
      transcript: sv.transcript,
      wakeWord: sv.wakeWord,
      provider: "server",
      start: sv.start,
      stop: sv.stop,
      speak: (text, opts) =>
        sv.speak(text, { voice: opts?.voice, speed: opts?.speed ?? opts?.rate }),
    }),
    [sv],
  );

  return server ? serverApi : bv;
}

function useBrowserVoice(onFinal?: (text: string) => void, enabled = true): VoiceAPI {
  const setAvatar = useAgentStore((s) => s.setAvatar);
  const recRef = useRef<any>(null);
  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [transcript, setTranscript] = useState("");

  useEffect(() => {
    if (!enabled) {
      setSupported(false);
      return;
    }
    const SR =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    setSupported(!!SR && typeof window.speechSynthesis !== "undefined");
    if (!SR) return;
    const rec = new SR();
    rec.lang = "en-US";
    rec.interimResults = true;
    rec.continuous = false;
    rec.onresult = (e: any) => {
      let interim = "";
      let final = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const r = e.results[i];
        if (r.isFinal) final += r[0].transcript;
        else interim += r[0].transcript;
      }
      const text = (final || interim).trim();
      setTranscript(text);
      if (final && onFinal) onFinal(final.trim());
    };
    rec.onstart = () => { setListening(true); setAvatar("listening"); };
    rec.onend   = () => { setListening(false); setAvatar("idle"); };
    rec.onerror = () => { setListening(false); setAvatar("idle"); };
    recRef.current = rec;
    return () => { try { rec.stop(); } catch { /* noop */ } };
  }, [enabled, onFinal, setAvatar]);

  const start = useCallback(() => {
    if (!enabled || !recRef.current) return;
    setTranscript("");
    try { recRef.current.start(); } catch { /* already started */ }
  }, [enabled]);

  const stop = useCallback(() => {
    if (!recRef.current) return;
    try { recRef.current.stop(); } catch { /* noop */ }
  }, []);

  const speak = useCallback(
    (text: string, opts?: { voice?: string; rate?: number }) => {
      if (!enabled || !("speechSynthesis" in window) || !text.trim()) return;
      const u = new SpeechSynthesisUtterance(text);
      const rate = opts?.rate ?? 1.0;
      u.rate = rate;
      const voices = window.speechSynthesis.getVoices();
      const envVoice = (import.meta as any).env?.VITE_AVATAR_VOICE_NAME as string | undefined;
      const preferred =
        voices.find((v) => v.name === opts?.voice) ||
        (envVoice ? voices.find((v) => v.name === envVoice) : undefined) ||
        voices.find((v) => /female|samantha|google uk/i.test(v.name)) ||
        voices[0];
      if (preferred) u.voice = preferred;

      // Estimated wall-clock duration based on a typical English speaking
      // rate (~14 chars / second at rate=1). The lip-sync engine just needs
      // an envelope; per-word timing is corrected below via onboundary.
      const totalMs = Math.max(400, (text.length / (14 * rate)) * 1000);

      u.onstart = () => {
        setSpeaking(true);
        setAvatar("speaking");
        // Seed the schedule so the mouth starts moving immediately even if
        // onboundary arrives late (or never — Safari).
        lipSync.scheduleFromText(text, totalMs);
      };
      u.onend   = () => {
        setSpeaking(false);
        setAvatar("idle");
        lipSync.reset();
      };
      u.onerror = () => {
        setSpeaking(false);
        setAvatar("idle");
        lipSync.reset();
      };

      // Replace the seed schedule with per-word pieces as boundaries fire.
      // `charIndex` and `charLength` come from the SpeechSynthesisEvent;
      // some engines omit `charLength`, so we infer the next word boundary.
      let lastWordEnd = 0;
      u.onboundary = (e: SpeechSynthesisEvent) => {
        if (e.name && e.name !== "word") return;
        const start = e.charIndex ?? lastWordEnd;
        let end = start + (e.charLength ?? 0);
        if (end <= start) {
          // Infer word end by walking until whitespace.
          end = start;
          while (end < text.length && !/\s/.test(text[end])) end += 1;
        }
        if (end <= start) return;
        const word = text.slice(start, end);
        // Per-word duration ~ proportional to character count.
        const wordMs = Math.max(120, (word.length / (14 * rate)) * 1000);
        lipSync.appendFromText(word + " ", wordMs);
        lastWordEnd = end + 1;
      };

      window.speechSynthesis.speak(u);
    },
    [enabled, setAvatar],
  );

  return {
    supported,
    listening,
    speaking,
    transcript,
    wakeWord: null,
    provider: "browser",
    start,
    stop,
    speak,
  };
}
