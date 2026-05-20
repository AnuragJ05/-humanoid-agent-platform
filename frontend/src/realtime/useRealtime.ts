import { useEffect, useRef } from "react";
import { useAgentStore, type RealtimeEvent } from "../store/useAgentStore";
import { getToken } from "../api/client";
import { getWsBase } from "../lib/wsBase";

/**
 * Connects to /api/realtime/ws once for the lifetime of the app and pushes
 * every event into the global Zustand store.
 */
export function useRealtime() {
  const pushEvent = useAgentStore((s) => s.pushEvent);
  const setApproval = useAgentStore((s) => s.setApproval);
  const removeApproval = useAgentStore((s) => s.removeApproval);
  const setConnected = useAgentStore((s) => s.setConnected);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    let cancelled = false;
    let reconnectTimer: number | undefined;

    function connect() {
      if (cancelled) return;
      const ws = new WebSocket(`${getWsBase()}/api/realtime/ws`);
      wsRef.current = ws;

      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: getToken() }));
      };

      ws.onmessage = (e) => {
        try {
          const evt: RealtimeEvent = JSON.parse(e.data);
          if (evt.type === "ready") {
            setConnected(true);
          }
          pushEvent(evt);
          if (evt.type === "approval.requested") {
            setApproval(evt as any);
          }
          if (evt.type === "approval.decided") {
            removeApproval((evt as any).approval_id);
          }
        } catch {
          /* ignore non-JSON */
        }
      };

      ws.onclose = () => {
        setConnected(false);
        if (cancelled) return;
        reconnectTimer = window.setTimeout(connect, 2000);
      };

      ws.onerror = () => {
        ws.close();
      };
    }

    connect();
    return () => {
      cancelled = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      wsRef.current?.close();
    };
  }, [pushEvent, setApproval, removeApproval, setConnected]);
}
