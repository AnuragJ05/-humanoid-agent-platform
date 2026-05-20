import { NavLink } from "react-router-dom";
import {
  LayoutDashboard,
  Terminal,
  History,
  ShieldCheck,
  Users,
  Boxes,
  Brain,
  Settings as SettingsIcon,
  CheckSquare,
  Siren,
  Wand2,
  Cpu,
  FileLock2,
  Bell,
  Terminal as TerminalSquare,
  Vault,
} from "lucide-react";
import { useAgentStore } from "../../store/useAgentStore";

const items = [
  { to: "/dashboard", label: "Dashboard",         Icon: LayoutDashboard, badge: false },
  { to: "/scenarios", label: "Scenarios",          Icon: Wand2, badge: false },
  { to: "/console",   label: "Live Agent Console", Icon: Terminal, badge: false },
  { to: "/approvals", label: "Approvals",          Icon: CheckSquare, badge: true },
  { to: "/incident",  label: "Incident Command",   Icon: Siren, badge: false },
  { to: "/history",   label: "Task History",       Icon: History, badge: false },
  { to: "/security",  label: "Security Center",    Icon: ShieldCheck, badge: false },
  { to: "/audit",     label: "Audit Verifier",     Icon: FileLock2, badge: false },
  { to: "/llm",       label: "LLM Router",         Icon: Cpu, badge: false },
  { to: "/execution", label: "Execution Console",  Icon: TerminalSquare, badge: false },
  { to: "/notifications", label: "Notifications",  Icon: Bell, badge: false },
  { to: "/users",     label: "Users",              Icon: Users, badge: false },
  { to: "/rbac",      label: "RBAC",               Icon: ShieldCheck, badge: false },
  { to: "/secrets",   label: "Secrets",            Icon: Vault, badge: false },
  { to: "/plugins",   label: "Plugins",            Icon: Boxes, badge: false },
  { to: "/memory",    label: "Memory",             Icon: Brain, badge: false },
  { to: "/settings",  label: "Settings",           Icon: SettingsIcon, badge: false },
];

export function Sidebar() {
  const pendingCount = useAgentStore((s) => s.pendingApprovals.length);
  return (
    <aside className="w-60 shrink-0 glass m-3 rounded-2xl flex flex-col">
      <div className="px-5 py-6 border-b border-white/5">
        <div className="text-sm font-semibold text-white leading-snug">
          Humanoid AI Operating Agent
        </div>
        <div className="text-[11px] text-white/50 leading-snug mt-1.5">
          Command center
        </div>
      </div>
      <nav className="flex-1 px-3 py-4 space-y-1">
        {items.map(({ to, label, Icon, badge }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              `flex items-center gap-3 px-3 py-2 rounded-lg text-sm transition-colors
              ${isActive
                ? "bg-hap-purple/20 text-white border border-hap-purple/40"
                : "text-white/70 hover:text-white hover:bg-white/5 border border-transparent"}`
            }
          >
            <Icon className="w-4 h-4" />
            <span className="flex-1">{label}</span>
            {badge && pendingCount > 0 && (
              <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-hap-warning/20 border border-hap-warning/40 text-hap-warning">
                {pendingCount}
              </span>
            )}
          </NavLink>
        ))}
      </nav>
      <div className="px-4 py-3 text-xs text-white/40 border-t border-white/5">
        HAOA · v0.1.0 · dev
      </div>
    </aside>
  );
}
