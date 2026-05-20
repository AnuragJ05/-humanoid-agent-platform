/**
 * Lip-sync controller — a singleton observable that the avatar renderer polls
 * via `useFrame` (60 Hz) so we never trigger a React re-render to move the
 * mouth. Producers schedule viseme frames (text-driven for now, audio-driven
 * later); consumers ask "what's the current viseme + weight?" each frame.
 */

import type { Viseme, VisemeFrame } from "./visemes";
import { SILENCE, scheduleVisemes, visemeAt } from "./visemes";

interface ScheduleEntry {
  startedAt: number;
  frames: VisemeFrame[];
}

class LipSyncController {
  private current: ScheduleEntry | null = null;
  private listeners = new Set<() => void>();

  /** Drop any in-flight schedule and silence the mouth. */
  reset(): void {
    this.current = null;
    this.notify();
  }

  /**
   * Replace the current schedule. `text` and `durationMs` are estimated by
   * the caller (e.g. word-rate * char count for `SpeechSynthesisUtterance`).
   */
  scheduleFromText(text: string, durationMs: number): void {
    const frames = scheduleVisemes(text, durationMs);
    if (frames.length === 0) {
      this.reset();
      return;
    }
    this.current = { startedAt: performance.now(), frames };
    this.notify();
  }

  /**
   * Append a chunk of new text mid-utterance (e.g. as `onboundary` fires
   * for each word). Re-bases timing onto `now` so the next word starts
   * immediately after the previous schedule ends.
   */
  appendFromText(text: string, durationMs: number): void {
    const newFrames = scheduleVisemes(text, durationMs);
    if (newFrames.length === 0) return;
    const now = performance.now();
    if (!this.current) {
      this.current = { startedAt: now, frames: newFrames };
    } else {
      // Compute the schedule's tail relative to "now".
      const last = this.current.frames[this.current.frames.length - 1];
      const tailEnd = this.current.startedAt + last.at + last.duration;
      const offset = Math.max(0, tailEnd - now);
      const rebased = newFrames.map((f) => ({ ...f, at: f.at + offset }));
      this.current.frames = [...this.current.frames, ...rebased];
    }
    this.notify();
  }

  /** Sample the current viseme. Cheap; safe to call inside useFrame. */
  sample(): { viseme: Viseme; weight: number } {
    if (!this.current) return { viseme: SILENCE, weight: 0 };
    const t = performance.now() - this.current.startedAt;
    const last = this.current.frames[this.current.frames.length - 1];
    if (t > last.at + last.duration + 60) {
      // Schedule fully drained — clear it so a future sample short-circuits.
      this.current = null;
      return { viseme: SILENCE, weight: 0 };
    }
    return visemeAt(this.current.frames, t);
  }

  isActive(): boolean {
    return this.current !== null;
  }

  /** Listeners are notified on schedule transitions, NOT on every frame. */
  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private notify(): void {
    for (const l of this.listeners) {
      try { l(); } catch { /* swallow */ }
    }
  }
}

export const lipSync = new LipSyncController();
