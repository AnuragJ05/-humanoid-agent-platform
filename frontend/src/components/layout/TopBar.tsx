import { Mic, Search, Bell, ShieldAlert, UserCog } from "lucide-react";
import { useAgentStore } from "../../store/useAgentStore";
import { getToken, setToken } from "../../api/client";

const DEV_USERS = [
  { token: "dev.alice.admin",     label: "alice · admin" },
  { token: "dev.bob.manager",     label: "bob · manager" },
  { token: "dev.carol.developer", label: "carol · developer" },
  { token: "dev.dave.devops",     label: "dave · devops" },
  { token: "dev.eve.qa",          label: "eve · qa" },
  { token: "dev.frank.readonly",  label: "frank · readonly" },
];

export function TopBar() {
  const mode = useAgentStore((s) => s.mode);
  const setMode = useAgentStore((s) => s.setMode);
  const currentToken = getToken();
  const currentUser = DEV_USERS.find((u) => u.token === currentToken)?.label || currentToken;

  return (
    <header className="m-3 mb-0 glass rounded-2xl px-4 py-3 flex items-center gap-4">
      <div className="relative flex-1 max-w-2xl">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-white/40" />
        <input
          className="w-full bg-white/5 border border-white/10 rounded-lg pl-9 pr-3 py-2 text-sm placeholder-white/40 focus:outline-none focus:border-hap-purple/60"
          placeholder="Ask HumynX anything…  e.g.  &quot;Review PR-1284&quot;"
        />
      </div>
      <div className="flex items-center gap-2 text-xs">
        <span className="text-white/50">Mode</span>
        <div className="flex bg-white/5 rounded-lg overflow-hidden border border-white/10">
          {(["auto", "assisted", "manual"] as const).map((m) => (
            <button
              key={m}
              onClick={() => setMode(m)}
              className={`px-3 py-1 transition-colors ${
                mode === m
                  ? "bg-hap-purple/30 text-white"
                  : "text-white/60 hover:text-white"
              }`}
            >
              {m}
            </button>
          ))}
        </div>
      </div>
      <button className="p-2 rounded-lg hover:bg-white/5 text-white/70" title="Voice">
        <Mic className="w-4 h-4" />
      </button>
      <button className="p-2 rounded-lg hover:bg-white/5 text-white/70" title="Notifications">
        <Bell className="w-4 h-4" />
      </button>
      <div className="flex items-center gap-2 px-2 py-1 rounded-lg border border-hap-purple/30 bg-hap-purple/10 text-xs">
        <ShieldAlert className="w-4 h-4 text-hap-purpleHi" />
        <span>{currentUser}</span>
      </div>
      <div className="flex items-center gap-1">
        <UserCog className="w-3.5 h-3.5 text-white/50" />
        <select
          value={currentToken}
          onChange={(e) => setToken(e.target.value)}
          className="bg-white/5 border border-white/10 rounded px-2 py-1 text-xs"
          title="Switch dev identity (reloads page)"
        >
          {DEV_USERS.map((u) => (
            <option key={u.token} value={u.token}>{u.label}</option>
          ))}
        </select>
      </div>
    </header>
  );
}
