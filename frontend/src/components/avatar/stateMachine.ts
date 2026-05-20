/**
 * Avatar state machine.
 *
 * Pure reducer that maps an inbound realtime event (or a UI hint) to the
 * next `AvatarState` + `AvatarEmotion`. Kept separate from the React hook
 * so it's trivially unit-testable and doesn't depend on Zustand or Three.
 *
 * Priority of inputs (high to low):
 *   1. explicit speaking/listening from useVoice (the user is talking or
 *      the agent is talking right now)
 *   2. realtime agent events (planning → thinking, completed → happy speak,
 *      failed → concerned speak, approval needed → focused thinking)
 *   3. fall back to idle
 */

import type {
  AvatarEmotion,
  AvatarState,
  RealtimeEvent,
} from "../../store/useAgentStore";

export interface AvatarSnapshot {
  state: AvatarState;
  emotion: AvatarEmotion;
}

export interface AvatarInputs {
  /** True when useVoice reports speaking. */
  voiceSpeaking: boolean;
  /** True when useVoice reports listening. */
  voiceListening: boolean;
  /** Whatever realtime event arrived most recently (or null). */
  lastEvent: RealtimeEvent | null;
  /** Wall-clock ms when `lastEvent` arrived. Used to age out events. */
  lastEventAt: number | null;
  /** Now() reference, injectable for tests. */
  now: number;
  /** Pending approval count (drives focused emotion). */
  pendingApprovals: number;
}

const SPEAKING_LINGER_MS = 1500;
const THINKING_LINGER_MS = 4000;

export function deriveAvatar(inputs: AvatarInputs): AvatarSnapshot {
  // 1. Explicit voice signals always win.
  if (inputs.voiceSpeaking) return { state: "speaking", emotion: emotionFor(inputs) };
  if (inputs.voiceListening) return { state: "listening", emotion: emotionFor(inputs) };

  // 2. Recent agent events.
  const ev = inputs.lastEvent;
  const age = inputs.lastEventAt != null ? inputs.now - inputs.lastEventAt : Infinity;

  if (ev) {
    switch (ev.type) {
      case "task.created":
      case "plan.ready":
      case "step.started":
      case "step.classified":
        if (age < THINKING_LINGER_MS) return { state: "thinking", emotion: "focused" };
        break;
      case "approval.requested":
        if (age < THINKING_LINGER_MS) return { state: "thinking", emotion: "focused" };
        break;
      case "step.completed":
      case "task.completed":
        if (age < SPEAKING_LINGER_MS) return { state: "speaking", emotion: "happy" };
        break;
      case "step.failed":
      case "task.failed":
        if (age < SPEAKING_LINGER_MS) return { state: "speaking", emotion: "concerned" };
        break;
      case "approval.decided": {
        const decision = (ev as { decision?: string }).decision;
        if (age < SPEAKING_LINGER_MS) {
          return {
            state: "speaking",
            emotion: decision === "approved" ? "happy" : "concerned",
          };
        }
        break;
      }
    }
  }

  // 3. Pending approvals nudge emotion even when idle.
  return {
    state: "idle",
    emotion: inputs.pendingApprovals > 0 ? "focused" : "neutral",
  };
}

function emotionFor(inputs: AvatarInputs): AvatarEmotion {
  if (inputs.pendingApprovals > 0) return "focused";
  return "neutral";
}
