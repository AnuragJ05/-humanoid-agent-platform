import { useCallback, useEffect, useRef, useState } from "react";
import { useAgentStore } from "../store/useAgentStore";
import { lipSync } from "../components/avatar/lipsync";
import { getToken } from "../api/client";
import { getWsBase } from "../lib/wsBase";

/**
 * Server-driven voice loop.
 *
 *  - Mic capture → AudioContext → Float32 frames → downsampled PCM16 16 kHz
 *    → binary WS frames into /api/voice/ws/stt.
 *  - Server emits JSON `partial`, `final`, `vad`, `wake.detected`, `end`.
 *  - TTS: client opens /api/voice/ws/tts on demand, sends `{type:"speak", text}`,
 *    receives binary audio chunks, decodes + plays via AudioBufferSource.
 *  - Barge-in: while TTS is playing, the client watches local mic energy
 *    (cheap RMS) and sends `{type:"cancel"}` upstream + stops local playback.
 *
 *  Falls back to no-op on browsers without `MediaRecorder`/`AudioContext`.
 */

const SAMPLE_RATE = 16_000;
const FRAME_MS = 100;
const FRAME_SAMPLES = (SAMPLE_RATE * FRAME_MS) / 1000;

export type ServerVoiceAPI = {
  supported: boolean;
  listening: boolean;
  speaking: boolean;
  transcript: string;
  wakeWord: string | null;
  start: () => Promise<void>;
  stop: () => void;
  speak: (text: string, opts?: { voice?: string; speed?: number }) => Promise<void>;
};

export function useServerVoice(
  onFinal?: (text: string) => void,
  enabled = true,
): ServerVoiceAPI {
  const setAvatar = useAgentStore((s) => s.setAvatar);

  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [transcript, setTranscript] = useState("");
  const [wakeWord, setWakeWord] = useState<string | null>(null);

  const sttWsRef = useRef<WebSocket | null>(null);
  const ttsWsRef = useRef<WebSocket | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const sourceNodeRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const procNodeRef = useRef<ScriptProcessorNode | null>(null);
  const muteNodeRef = useRef<GainNode | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const playSourcesRef = useRef<AudioBufferSourceNode[]>([]);
  const playStartTimeRef = useRef<number>(0);

  // Local mic energy used for barge-in detection while TTS is playing.
  const lastEnergyRef = useRef<number>(0);
  const speakingRef = useRef(false);
  speakingRef.current = speaking;

  useEffect(() => {
    if (!enabled) {
      setSupported(false);
      return;
    }
    setSupported(
      typeof window !== "undefined" &&
      typeof (window as any).AudioContext !== "undefined" &&
      typeof navigator !== "undefined" &&
      !!navigator.mediaDevices?.getUserMedia,
    );
  }, [enabled]);

  const stop = useCallback(() => {
    try { sttWsRef.current?.send(JSON.stringify({ type: "close" })); } catch { /* */ }
    try { sttWsRef.current?.close(); } catch { /* */ }
    sttWsRef.current = null;
    procNodeRef.current?.disconnect();
    sourceNodeRef.current?.disconnect();
    muteNodeRef.current?.disconnect();
    procNodeRef.current = null;
    sourceNodeRef.current = null;
    muteNodeRef.current = null;
    mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
    mediaStreamRef.current = null;
    setListening(false);
    setAvatar("idle");
  }, [setAvatar]);

  const stopAllPlayback = useCallback(() => {
    for (const node of playSourcesRef.current) {
      try { node.stop(0); } catch { /* */ }
      try { node.disconnect(); } catch { /* */ }
    }
    playSourcesRef.current = [];
    playStartTimeRef.current = 0;
    setSpeaking(false);
    setAvatar("idle");
    lipSync.reset();
  }, [setAvatar]);

  const start = useCallback(async () => {
    if (!enabled || !supported || sttWsRef.current) return;
    try {
      // Avoid forcing sampleRate/channelCount — some Windows drivers + Electron
      // reject or glitch; we resample in software from ctx.sampleRate anyway.
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      mediaStreamRef.current = stream;

      const Ctx = (window as any).AudioContext || (window as any).webkitAudioContext;
      const ctx: AudioContext = audioCtxRef.current ?? new Ctx({ sampleRate: SAMPLE_RATE });
      audioCtxRef.current = ctx;
      if (ctx.state === "suspended") await ctx.resume();

      const ws = new WebSocket(`${getWsBase()}/api/voice/ws/stt`);
      ws.binaryType = "arraybuffer";
      sttWsRef.current = ws;

      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: getToken() }));
        ws.send(JSON.stringify({
          type: "hello", sample_rate: SAMPLE_RATE, encoding: "pcm16", language: "en",
        }));
        setListening(true);
        setAvatar("listening");
      };

      ws.onmessage = (e) => {
        if (typeof e.data !== "string") return;
        try {
          const msg = JSON.parse(e.data);
          if (msg.type === "partial") {
            setTranscript(String(msg.text ?? ""));
          } else if (msg.type === "final") {
            const text = String(msg.text ?? "").trim();
            setTranscript(text);
            if (text && onFinal) onFinal(text);
          } else if (msg.type === "wake.detected") {
            setWakeWord(String(msg.phrase ?? ""));
            setTimeout(() => setWakeWord(null), 1500);
          }
        } catch {
          /* ignore */
        }
      };

      ws.onclose = () => {
        if (sttWsRef.current === ws) {
          sttWsRef.current = null;
          setListening(false);
          setAvatar("idle");
        }
      };

      ws.onerror = () => { try { ws.close(); } catch { /* */ } };

      // PCM downsample + frame batching pipeline.
      const source = ctx.createMediaStreamSource(stream);
      sourceNodeRef.current = source;
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      procNodeRef.current = proc;
      const inboundBuf: number[] = [];

      proc.onaudioprocess = (ev: AudioProcessingEvent) => {
        const input = ev.inputBuffer.getChannelData(0);
        // Source rate may differ from SAMPLE_RATE if the device fixed the rate.
        const inRate = ctx.sampleRate;
        const ratio = inRate / SAMPLE_RATE;
        // Track local energy for barge-in.
        let sumSq = 0;
        for (let i = 0; i < input.length; i++) sumSq += input[i] * input[i];
        const energy = Math.sqrt(sumSq / input.length);
        lastEnergyRef.current = energy;
        if (speakingRef.current && energy > 0.04) {
          // Local barge-in: stop playback + tell server to cancel synthesis.
          stopAllPlayback();
          try { ttsWsRef.current?.send(JSON.stringify({ type: "cancel" })); } catch { /* */ }
        }
        // Downsample to 16k and quantize to PCM16 LE.
        for (let i = 0; i < input.length; i += ratio) {
          const idx = Math.floor(i);
          const sample = Math.max(-1, Math.min(1, input[idx]));
          inboundBuf.push(sample < 0 ? sample * 0x8000 : sample * 0x7fff);
        }
        while (inboundBuf.length >= FRAME_SAMPLES) {
          const slice = inboundBuf.splice(0, FRAME_SAMPLES);
          const buf = new ArrayBuffer(slice.length * 2);
          const view = new DataView(buf);
          for (let i = 0; i < slice.length; i++) {
            view.setInt16(i * 2, slice[i] | 0, true);
          }
          if (ws.readyState === WebSocket.OPEN) {
            try { ws.send(buf); } catch { /* dropped */ }
          }
        }
      };
      // Keep the processor in the graph (required for callbacks) but do not
      // route raw mic to speakers — that causes echo and can stress the audio
      // stack (sometimes noisy Chromium stderr during capture).
      const mute = ctx.createGain();
      mute.gain.value = 0;
      muteNodeRef.current = mute;
      source.connect(proc);
      proc.connect(mute);
      mute.connect(ctx.destination);
    } catch (e) {
      // Surface failures by leaving listening=false; UI shows "Voice n/a".
      console.error("[useServerVoice] start failed", e);
      stop();
    }
  }, [enabled, onFinal, setAvatar, stop, stopAllPlayback, supported]);

  const speak = useCallback(
    async (text: string, opts?: { voice?: string; speed?: number }) => {
      if (!enabled || !supported || !text.trim()) return;
      // Open a fresh TTS WS per utterance — keeps cancellation simple.
      try { ttsWsRef.current?.close(); } catch { /* */ }
      stopAllPlayback();

      const Ctx = (window as any).AudioContext || (window as any).webkitAudioContext;
      const ctx: AudioContext = audioCtxRef.current ?? new Ctx({ sampleRate: SAMPLE_RATE });
      audioCtxRef.current = ctx;
      if (ctx.state === "suspended") await ctx.resume();

      const ws = new WebSocket(`${getWsBase()}/api/voice/ws/tts`);
      ws.binaryType = "arraybuffer";
      ttsWsRef.current = ws;
      let mime = "application/octet-stream";

      // Estimate utterance duration so the lip-sync engine has an envelope.
      const speed = opts?.speed ?? 1.0;
      const estMs = Math.max(400, (text.length / (14 * speed)) * 1000);

      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: getToken() }));
        ws.send(JSON.stringify({
          type: "speak", text, voice: opts?.voice, speed,
        }));
        setSpeaking(true);
        setAvatar("speaking");
        lipSync.scheduleFromText(text, estMs);
      };

      ws.onmessage = async (e) => {
        if (typeof e.data === "string") {
          try {
            const msg = JSON.parse(e.data);
            if (msg.type === "ready") mime = String(msg.mime ?? mime);
            else if (msg.type === "end") {
              setSpeaking(false);
              setAvatar("idle");
              lipSync.reset();
              try { ws.close(); } catch { /* */ }
            } else if (msg.type === "error") {
              console.warn("[tts] error:", msg.detail);
            }
          } catch { /* */ }
          return;
        }
        // Binary audio chunk.
        try {
          const data = e.data as ArrayBuffer;
          if (mime.startsWith("audio/pcm")) {
            // Raw PCM16 LE. Decode manually.
            const buffer = pcm16ToAudioBuffer(ctx, new Int16Array(data));
            schedulePlayback(ctx, buffer);
          } else {
            // Compressed (mp3 / wav / opus). Try decodeAudioData; if it fails
            // (e.g. partial frame), buffer until we have a self-contained chunk.
            const decoded = await ctx.decodeAudioData(data.slice(0));
            schedulePlayback(ctx, decoded);
          }
        } catch (err) {
          // decodeAudioData throws on partial frames for codec-bounded formats.
          // For mp3 we'd ideally accumulate, but most TTS backends emit
          // self-contained chunks. Log and continue.
          console.debug("[tts] decode skipped", err);
        }
      };

      ws.onclose = () => {
        setSpeaking(false);
        setAvatar("idle");
        lipSync.reset();
      };
      ws.onerror = () => { try { ws.close(); } catch { /* */ } };
    },
    [enabled, setAvatar, stopAllPlayback, supported],
  );

  function schedulePlayback(ctx: AudioContext, buffer: AudioBuffer) {
    const node = ctx.createBufferSource();
    node.buffer = buffer;
    node.connect(ctx.destination);
    const now = ctx.currentTime;
    const startAt = Math.max(now, playStartTimeRef.current);
    node.start(startAt);
    playStartTimeRef.current = startAt + buffer.duration;
    playSourcesRef.current.push(node);
    node.onended = () => {
      playSourcesRef.current = playSourcesRef.current.filter((n) => n !== node);
    };
  }

  return { supported, listening, speaking, transcript, wakeWord, start, stop, speak };
}

function pcm16ToAudioBuffer(ctx: AudioContext, pcm: Int16Array): AudioBuffer {
  const buf = ctx.createBuffer(1, pcm.length, SAMPLE_RATE);
  const data = buf.getChannelData(0);
  for (let i = 0; i < pcm.length; i++) data[i] = pcm[i] / 0x8000;
  return buf;
}
