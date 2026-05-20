import { useEffect } from "react";
import { HumanoidAvatarFloating } from "../components/avatar/HumanoidAvatarFloating";
import { ApprovalModal } from "../components/approval/ApprovalModal";
import { useRealtime } from "../realtime/useRealtime";

/**
 * Minimal surface for the always-on-top Electron shell: only the floating avatar,
 * realtime subscription, and approval modal (same behavior as the main app chrome).
 */
export function AvatarWidget() {
  useRealtime();

  useEffect(() => {
    document.documentElement.classList.add("avatar-widget-mode");
    return () => {
      document.documentElement.classList.remove("avatar-widget-mode");
    };
  }, []);

  return (
    <div className="fixed inset-0 overflow-hidden bg-transparent">
      <HumanoidAvatarFloating embed />
      <ApprovalModal />
    </div>
  );
}
