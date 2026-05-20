import { Route, Routes, Navigate, Outlet } from "react-router-dom";
import { Sidebar } from "./components/layout/Sidebar";
import { TopBar } from "./components/layout/TopBar";
import { Dashboard } from "./pages/Dashboard";
import { LiveAgentConsole } from "./pages/LiveAgentConsole";
import { TaskHistory } from "./pages/TaskHistory";
import { SecurityCenter } from "./pages/SecurityCenter";
import { RBACManagement } from "./pages/RBACManagement";
import { PluginMarketplace } from "./pages/PluginMarketplace";
import { MemoryViewer } from "./pages/MemoryViewer";
import { Settings } from "./pages/Settings";
import { Login } from "./pages/Login";
import { AvatarWidget } from "./pages/AvatarWidget";
import { Approvals } from "./pages/Approvals";
import { Scenarios } from "./pages/Scenarios";
import { IncidentCommand } from "./pages/IncidentCommand";
import { AuditVerify } from "./pages/AuditVerify";
import { LLMDashboard } from "./pages/LLMDashboard";
import { Notifications } from "./pages/Notifications";
import { ExecutionConsole } from "./pages/ExecutionConsole";
import { Users } from "./pages/Users";
import { Secrets } from "./pages/Secrets";
import { Tour } from "./components/tour/Tour";
import { HumanoidAvatarFloating } from "./components/avatar/HumanoidAvatarFloating";
import { ApprovalModal } from "./components/approval/ApprovalModal";
import { useRealtime } from "./realtime/useRealtime";

/** Authenticated / main app chrome — realtime WS only runs here, not on `/login`. */
function MainLayout() {
  useRealtime();
  return (
    <div className="flex h-full text-white">
      <Sidebar />
      <div className="flex-1 flex flex-col min-w-0">
        <TopBar />
        <main className="flex-1 overflow-y-auto p-6 scrollbar-thin">
          <Outlet />
        </main>
      </div>
      <HumanoidAvatarFloating />
      <ApprovalModal />
      <Tour />
    </div>
  );
}

export function App() {
  return (
    <Routes>
      <Route
        path="/login"
        element={
          <div className="h-full flex flex-col">
            <Login />
          </div>
        }
      />
      <Route path="/avatar-widget" element={<AvatarWidget />} />
      {/* Pathless layout: only renders when a child matches — never steals `/login`. */}
      <Route element={<MainLayout />}>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/console" element={<LiveAgentConsole />} />
        <Route path="/history" element={<TaskHistory />} />
        <Route path="/scenarios" element={<Scenarios />} />
        <Route path="/approvals" element={<Approvals />} />
        <Route path="/incident" element={<IncidentCommand />} />
        <Route path="/audit" element={<AuditVerify />} />
        <Route path="/llm" element={<LLMDashboard />} />
        <Route path="/notifications" element={<Notifications />} />
        <Route path="/execution" element={<ExecutionConsole />} />
        <Route path="/security" element={<SecurityCenter />} />
        <Route path="/rbac" element={<RBACManagement />} />
        <Route path="/users" element={<Users />} />
        <Route path="/secrets" element={<Secrets />} />
        <Route path="/plugins" element={<PluginMarketplace />} />
        <Route path="/memory" element={<MemoryViewer />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<Navigate to="/dashboard" replace />} />
      </Route>
    </Routes>
  );
}
