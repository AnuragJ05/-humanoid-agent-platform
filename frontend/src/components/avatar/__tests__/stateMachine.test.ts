import { describe, expect, it } from "vitest";
import { deriveAvatar } from "../stateMachine";
import type { RealtimeEvent } from "../../../store/useAgentStore";

const NOW = 1_000_000;

function inputs(over: Partial<Parameters<typeof deriveAvatar>[0]> = {}) {
  return {
    voiceSpeaking: false,
    voiceListening: false,
    lastEvent: null as RealtimeEvent | null,
    lastEventAt: null as number | null,
    now: NOW,
    pendingApprovals: 0,
    ...over,
  };
}

describe("deriveAvatar", () => {
  it("idle by default", () => {
    expect(deriveAvatar(inputs())).toEqual({ state: "idle", emotion: "neutral" });
  });

  it("voice listening always wins", () => {
    const r = deriveAvatar(inputs({
      voiceListening: true,
      lastEvent: { type: "task.completed", task_id: "t" },
      lastEventAt: NOW,
    }));
    expect(r.state).toBe("listening");
  });

  it("voice speaking always wins", () => {
    const r = deriveAvatar(inputs({
      voiceSpeaking: true,
      lastEvent: { type: "task.failed", task_id: "t" },
      lastEventAt: NOW,
    }));
    expect(r.state).toBe("speaking");
  });

  it("recent task.completed transitions to speaking + happy", () => {
    const r = deriveAvatar(inputs({
      lastEvent: { type: "task.completed", task_id: "t" },
      lastEventAt: NOW - 200,
    }));
    expect(r).toEqual({ state: "speaking", emotion: "happy" });
  });

  it("recent task.failed transitions to speaking + concerned", () => {
    const r = deriveAvatar(inputs({
      lastEvent: { type: "task.failed", task_id: "t" },
      lastEventAt: NOW - 200,
    }));
    expect(r).toEqual({ state: "speaking", emotion: "concerned" });
  });

  it("plan.ready / step.started → thinking + focused", () => {
    expect(
      deriveAvatar(inputs({
        lastEvent: { type: "plan.ready", task_id: "t", steps: [] },
        lastEventAt: NOW - 100,
      })),
    ).toEqual({ state: "thinking", emotion: "focused" });
    expect(
      deriveAvatar(inputs({
        lastEvent: { type: "step.started", task_id: "t", idx: 0, step: {} },
        lastEventAt: NOW - 100,
      })),
    ).toEqual({ state: "thinking", emotion: "focused" });
  });

  it("aged-out events fall back to idle", () => {
    const r = deriveAvatar(inputs({
      lastEvent: { type: "task.completed", task_id: "t" },
      lastEventAt: NOW - 30_000,
    }));
    expect(r.state).toBe("idle");
  });

  it("pending approvals nudge emotion to focused even when idle", () => {
    const r = deriveAvatar(inputs({ pendingApprovals: 3 }));
    expect(r).toEqual({ state: "idle", emotion: "focused" });
  });

  it("approval.decided differentiates approved vs rejected emotion", () => {
    const ok = deriveAvatar(inputs({
      lastEvent: { type: "approval.decided", approval_id: "a", step_id: "s", decision: "approved" } as RealtimeEvent,
      lastEventAt: NOW - 100,
    }));
    expect(ok).toEqual({ state: "speaking", emotion: "happy" });

    const bad = deriveAvatar(inputs({
      lastEvent: { type: "approval.decided", approval_id: "a", step_id: "s", decision: "rejected" } as RealtimeEvent,
      lastEventAt: NOW - 100,
    }));
    expect(bad).toEqual({ state: "speaking", emotion: "concerned" });
  });
});
