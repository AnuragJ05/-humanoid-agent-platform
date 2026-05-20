import { Suspense, useState } from "react";
import type { AvatarEmotion, AvatarState } from "../../store/useAgentStore";
import { HumanoidHeadGLB } from "./HumanoidHeadGLB";
import { HumanoidHeadProcedural } from "./HumanoidHeadProcedural";

const GLB_URL = ((import.meta as any).env?.VITE_AVATAR_GLB_URL ?? "").trim();

/**
 * Picks the GLB head when `VITE_AVATAR_GLB_URL` is configured AND loadable;
 * otherwise renders the procedural 3D robot bust. Any GLB load failure falls back to
 * procedural so the avatar is never blank.
 */
export function HumanoidHead({
  state,
  emotion,
}: {
  state: AvatarState;
  emotion: AvatarEmotion;
}) {
  const [glbBroken, setGlbBroken] = useState(false);
  if (!GLB_URL || glbBroken) {
    return <HumanoidHeadProcedural state={state} emotion={emotion} />;
  }
  return (
    <Suspense fallback={<HumanoidHeadProcedural state={state} emotion={emotion} />}>
      <ErrorBoundary onError={() => setGlbBroken(true)}>
        <HumanoidHeadGLB
          url={GLB_URL}
          state={state}
          emotion={emotion}
          onError={() => setGlbBroken(true)}
        />
      </ErrorBoundary>
    </Suspense>
  );
}

// Minimal error boundary so a broken GLB url doesn't crash the whole app.
import { Component, type ReactNode } from "react";

class ErrorBoundary extends Component<
  { children: ReactNode; onError: () => void },
  { hasError: boolean }
> {
  constructor(props: { children: ReactNode; onError: () => void }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  componentDidCatch(): void {
    this.props.onError();
  }
  render(): ReactNode {
    if (this.state.hasError) return null;
    return this.props.children;
  }
}
