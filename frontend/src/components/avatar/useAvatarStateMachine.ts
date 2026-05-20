/**
 * Subscribes to the realtime event stream + voice signals and pushes the
 * derived `(state, emotion)` snapshot into the global store on every change.
 *
 * Mounted once from the floating avatar shell; cheap to call and idempotent.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useAgentStore } from "../../store/useAgentStore";
import { deriveAvatar } from "./stateMachine";

export function useAvatarStateMachine(opts: {
  voiceSpeaking: boolean;
  voiceListening: boolean;
}) {
  const events = useAgentStore((s) => s.events);
  const pendingApprovals = useAgentStore((s) => s.pendingApprovals.length);
  const setAvatar = useAgentStore((s) => s.setAvatar);
  const setEmotion = useAgentStore((s) => s.setEmotion);

  const lastEvent = events[events.length - 1] ?? null;
  // Track the wall-clock time at which we observed the most recent event so
  // the "linger" windows in the reducer can age out.
  const lastEventAtRef = useRef<number | null>(null);
  const lastSeenIndexRef = useRef<number>(-1);
  if (events.length - 1 !== lastSeenIndexRef.current) {
    lastSeenIndexRef.current = events.length - 1;
    lastEventAtRef.current = lastEvent ? performance.now() : null;
  }

  // Refresh `now` at 4 Hz so linger windows expire even when no new event arrives.
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(performance.now()), 250);
    return () => window.clearInterval(id);
  }, []);

  const snapshot = useMemo(
    () =>
      deriveAvatar({
        voiceSpeaking: opts.voiceSpeaking,
        voiceListening: opts.voiceListening,
        lastEvent,
        lastEventAt: lastEventAtRef.current,
        now,
        pendingApprovals,
      }),
    [opts.voiceSpeaking, opts.voiceListening, lastEvent, pendingApprovals, now],
  );

  useEffect(() => {
    setAvatar(snapshot.state);
    setEmotion(snapshot.emotion);
  }, [snapshot.state, snapshot.emotion, setAvatar, setEmotion]);

  return snapshot;
}
