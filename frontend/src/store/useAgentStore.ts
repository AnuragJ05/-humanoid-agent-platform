import { create } from "zustand";

export type AgentMode = "auto" | "assisted" | "manual";
export type AvatarState = "idle" | "listening" | "thinking" | "speaking";
export type AvatarEmotion = "neutral" | "focused" | "concerned" | "happy";

export type RealtimeEvent =
  | { type: "ready"; user_id: string; tenant_id: string; channel: string }
  | { type: "task.created"; task_id: string; role: string; session_id?: string }
  | { type: "plan.ready"; task_id: string; steps: unknown[] }
  | { type: "step.started"; task_id: string; idx: number; step: any }
  | { type: "step.classified"; task_id: string; idx: number; assessment: any }
  | { type: "step.completed"; task_id: string; idx: number; result: any }
  | { type: "step.failed"; task_id: string; idx: number; reason: string; result?: unknown }
  | { type: "task.completed"; task_id: string }
  | { type: "task.failed"; task_id: string; reason?: string }
  | {
      type: "approval.requested";
      approval_id: string;
      step_id: string;
      capability: string;
      args: Record<string, any>;
      assessment: {
        level: "safe" | "caution" | "destructive" | "irreversible";
        score: number;
        reasons: string[];
        reversibility: string;
        blast_radius: number;
        target_env: string;
        dry_run_supported: boolean;
        requires_two_person: boolean;
      };
      diff_preview?: any;
      expires_at: string;
      two_person: boolean;
    }
  | {
      type: "approval.decided";
      approval_id: string;
      step_id: string;
      decision: string;
      decided_by?: string;
      ticket?: any;
    };

export type ApprovalRequest = Extract<RealtimeEvent, { type: "approval.requested" }>;

type AgentState = {
  mode: AgentMode;
  avatar: AvatarState;
  emotion: AvatarEmotion;
  connected: boolean;
  pendingApprovals: ApprovalRequest[];
  events: RealtimeEvent[];
  setMode: (mode: AgentMode) => void;
  setAvatar: (state: AvatarState) => void;
  setEmotion: (e: AvatarEmotion) => void;
  setConnected: (v: boolean) => void;
  pushEvent: (e: RealtimeEvent) => void;
  setApproval: (a: ApprovalRequest) => void;
  removeApproval: (id: string) => void;
};

export const useAgentStore = create<AgentState>((set) => ({
  mode: "assisted",
  avatar: "idle",
  emotion: "neutral",
  connected: false,
  pendingApprovals: [],
  events: [],
  setMode: (mode) => set({ mode }),
  setAvatar: (avatar) => set({ avatar }),
  setEmotion: (emotion) => set({ emotion }),
  setConnected: (connected) => set({ connected }),
  pushEvent: (e) =>
    set((s) => {
      // Same task.created may arrive via HTTP bootstrap and Redis/WebSocket — keep one row.
      if (e.type === "task.created" && "task_id" in e && (e as { task_id?: string }).task_id) {
        const tid = (e as { task_id: string }).task_id;
        if (s.events.some((x) => x.type === "task.created" && (x as { task_id?: string }).task_id === tid)) {
          return s;
        }
      }
      return { events: [...s.events.slice(-199), e] };
    }),
  setApproval: (a) =>
    set((s) => ({
      pendingApprovals: [
        a,
        ...s.pendingApprovals.filter((x) => x.approval_id !== a.approval_id),
      ],
    })),
  removeApproval: (id) =>
    set((s) => ({
      pendingApprovals: s.pendingApprovals.filter((x) => x.approval_id !== id),
    })),
}));
