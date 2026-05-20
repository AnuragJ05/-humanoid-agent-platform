import { useEffect, useMemo, useState } from "react";
import { ChevronDown, Clipboard, ExternalLink, Plug, RefreshCcw, Search, Settings2 } from "lucide-react";
import { api } from "../api/client";

type RiskHint = "safe" | "caution" | "destructive";
type Action = {
  name: string;
  description: string;
  capability: string;
  args_schema?: Record<string, unknown>;
  risk_hint?: RiskHint;
};

type ConnectorSetup = {
  configured: boolean;
  stub?: boolean;
  title?: string;
  summary?: string;
  env_vars?: string[];
  steps?: string[];
  docs_url?: string;
  extra_notes?: string;
};

type Connector = {
  name: string;
  live: boolean;
  setup?: ConnectorSetup;
  capabilities: string[];
  actions: Action[];
};

/** Host-side bridge — same command as setup_hints desktop steps (repo root). */
const DESKTOP_BRIDGE_START_CMD =
  "cd contrib/desktop-bridge && pip install -r requirements.txt && python main.py";

const RISK_BADGE: Record<RiskHint, string> = {
  safe: "bg-hap-success/15 border-hap-success/40 text-hap-success",
  caution: "bg-amber-500/15 border-amber-500/40 text-amber-300",
  destructive: "bg-red-500/15 border-red-500/40 text-red-300",
};

export function PluginMarketplace() {
  const [list, setList] = useState<Connector[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [showLiveOnly, setShowLiveOnly] = useState(false);

  async function refresh() {
    setLoading(true);
    setLoadError(null);
    try {
      const r = await api<{ connectors: Connector[] }>("/api/connectors/connectors");
      setList(r.connectors);
    } catch (e) {
      setList([]);
      setLoadError(e instanceof Error ? e.message : "Failed to load plugins");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  const matched = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return list.filter((c) => {
      if (showLiveOnly && !c.live) return false;
      if (!q) return true;
      if (c.name.toLowerCase().includes(q)) return true;
      return c.actions.some((a) => a.name.toLowerCase().includes(q));
    });
  }, [list, filter, showLiveOnly]);

  const livePlugins = useMemo(() => matched.filter((c) => c.live), [matched]);
  const configurePlugins = useMemo(() => matched.filter((c) => !c.live), [matched]);

  const liveTotal = list.filter((c) => c.live).length;
  const configureTotal = list.length - liveTotal;

  return (
    <div className="space-y-10">
      <div className="flex flex-col sm:flex-row sm:items-start sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold neon-text">Plugin Marketplace</h1>
          <p className="text-sm text-white/60 mt-1">
            <span className="text-white/80">{liveTotal}</span> live ·{" "}
            <span className="text-white/50">{configureTotal}</span> to configure
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {loadError && (
            <span className="text-xs text-red-400/95 max-w-xs sm:max-w-md" title={loadError}>
              {loadError}
            </span>
          )}
          <label className="flex items-center gap-2 text-xs text-white/60">
            <input
              type="checkbox"
              checked={showLiveOnly}
              onChange={(e) => setShowLiveOnly(e.target.checked)}
              className="accent-hap-purpleHi"
            />
            Live only
          </label>
          <div className="relative">
            <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-white/40" />
            <input
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Search connectors or actions"
              className="text-xs pl-7 pr-3 py-2 rounded-lg bg-white/5 border border-white/10 outline-none focus:border-hap-purpleHi/60 w-56"
            />
          </div>
          <button
            type="button"
            onClick={() => void refresh()}
            disabled={loading}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50"
          >
            <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Section 1 — Live plugins */}
      <section className="space-y-3">
        <div className="border-b border-white/10 pb-3">
          <h2 className="text-lg font-semibold text-white flex items-center gap-2">
            <span className="inline-block h-2 w-2 rounded-full bg-hap-success shrink-0" aria-hidden />
            Live plugins
          </h2>
          <p className="text-sm text-white/55 mt-1">
            Connected and ready — credentials or host access validated for these integrations.
          </p>
        </div>
        {livePlugins.length === 0 ? (
          !loading ? (
            <div className="glass rounded-2xl p-8 text-center text-white/45 text-sm">
              {filter.trim() || showLiveOnly
                ? "No live plugins match the current filter."
                : "No plugins are live yet. Configure integrations below."}
            </div>
          ) : (
            <div className="glass rounded-2xl p-8 text-center text-white/45 text-sm">Loading plugins…</div>
          )
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
            {livePlugins.map((c) => (
              <ConnectorCard key={c.name} connector={c} onRefresh={() => void refresh()} section="live" />
            ))}
          </div>
        )}
      </section>

      {/* Section 2 — Plugins to configure */}
      {!showLiveOnly && (
        <section className="space-y-3">
          <div className="border-b border-amber-500/25 pb-3">
            <h2 className="text-lg font-semibold text-amber-100/95 flex items-center gap-2">
              <Settings2 className="w-5 h-5 text-amber-300/90 shrink-0" />
              Plugins to configure
            </h2>
            <p className="text-sm text-white/55 mt-1 leading-relaxed">
              Add credentials or host access (Docker socket, kubeconfig path, etc.). Use{" "}
              <strong className="font-medium text-white/80">Save</strong> on each card (stored server-side in{" "}
              <code className="text-xs px-1 py-0.5 rounded bg-black/30 border border-white/10">HAP_CONNECTOR_SECRETS_PATH</code>
              ), or set variables in{" "}
              <code className="text-xs px-1 py-0.5 rounded bg-black/30 border border-white/10">infrastructure/docker/.env</code>{" "}
              and restart <code className="text-xs px-1 py-0.5 rounded bg-black/30 border border-white/10">tool-connector-service</code>
              . Roadmap entries appear here until those connectors ship.
            </p>
          </div>
          {configurePlugins.length === 0 ? (
            !loading ? (
              <div className="glass rounded-2xl p-8 text-center text-white/45 text-sm">
                {filter.trim() ? "Nothing left to configure matches the search." : "Everything available is live."}
              </div>
            ) : (
              <div className="glass rounded-2xl p-8 text-center text-white/45 text-sm">Loading plugins…</div>
            )
          ) : (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {configurePlugins.map((c) => (
                <ConnectorCard key={c.name} connector={c} onRefresh={() => void refresh()} section="configure" />
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  );
}

function ConnectorCard({
  connector: c,
  onRefresh,
  section,
}: {
  connector: Connector;
  onRefresh: () => void | Promise<void>;
  section: "live" | "configure";
}) {
  const [open, setOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [copyNotice, setCopyNotice] = useState<string | null>(null);
  const writeCount = c.actions.filter((a) => (a.risk_hint ?? "safe") !== "safe").length;
  const setup = c.setup;
  const showConfigure = !c.live && setup && !setup.configured;
  const envKeys = setup?.env_vars ?? [];
  const canUseForm = showConfigure && !setup?.stub && envKeys.length > 0;

  async function saveFromUi() {
    setFormError(null);
    const values: Record<string, string> = {};
    for (const k of envKeys) {
      const v = (draft[k] ?? "").trim();
      if (v !== "") values[k] = v;
    }
    setSaving(true);
    try {
      await api(`/api/connectors/connectors/${encodeURIComponent(c.name)}/configure`, {
        method: "POST",
        body: JSON.stringify({ values }),
      });
      await onRefresh();
      setDraft({});
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function clearSaved() {
    if (!confirm(`Clear UI-saved secrets for ${c.name}? Environment variables from .env are unchanged.`)) return;
    setFormError(null);
    setSaving(true);
    try {
      await api(`/api/connectors/connectors/${encodeURIComponent(c.name)}/configure`, { method: "DELETE" });
      await onRefresh();
      setDraft({});
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Clear failed");
    } finally {
      setSaving(false);
    }
  }

  const cardShell =
    section === "live"
      ? "glass rounded-2xl p-5 flex flex-col border-l-2 border-hap-success/45"
      : "glass rounded-2xl p-5 flex flex-col border-l-2 border-amber-500/25";

  return (
    <div className={cardShell}>
      <div className="flex items-center gap-2 min-w-0">
        <Plug className="w-4 h-4 text-hap-purpleHi shrink-0" />
        <div className="font-medium capitalize truncate">{c.name}</div>
      </div>

      <div className="mt-2 text-xs text-white/60 space-y-1">
        <div>{c.capabilities.length} capabilit{c.capabilities.length === 1 ? "y" : "ies"}</div>
        <div>
          {c.actions.length} action{c.actions.length === 1 ? "" : "s"}
          {writeCount > 0 && (
            <span className="ml-1 text-amber-300">· {writeCount} require approval</span>
          )}
        </div>
      </div>

      {showConfigure && (
        <div className="mt-3">
          <button
            type="button"
            onClick={() => setSetupOpen(!setupOpen)}
            className="w-full flex items-center justify-between gap-2 text-xs px-3 py-2 rounded-lg bg-hap-purpleHi/15 border border-hap-purpleHi/40 text-hap-purpleHi hover:bg-hap-purpleHi/25 transition-colors"
          >
            <span className="flex items-center gap-2 font-medium">
              <Settings2 className="w-3.5 h-3.5" />
              {setup.stub ? "Roadmap (coming soon)" : "Setup & credentials"}
            </span>
            <ChevronDown className={`w-4 h-4 transition-transform ${setupOpen ? "rotate-180" : ""}`} />
          </button>

          {setupOpen && (
            <div className="mt-2 rounded-lg border border-white/10 bg-black/20 p-3 text-xs space-y-3 text-white/75">
              {setup.stub ? (
                <p className="text-white/70 leading-relaxed">{setup.summary}</p>
              ) : (
                <>
                  <p className="leading-relaxed">{setup.summary}</p>
                  {setup.env_vars && setup.env_vars.length > 0 && (
                    <div>
                      <div className="text-[10px] uppercase tracking-wider text-white/45 mb-1.5">Environment variables</div>
                      <ul className="font-mono text-[11px] space-y-1">
                        {setup.env_vars.map((ev) => (
                          <li key={ev} className="text-hap-purpleHi/90">
                            {ev}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {canUseForm && (
                    <div className="border-t border-white/10 pt-3 space-y-2">
                      <div className="text-[10px] uppercase tracking-wider text-white/45">Save via UI (server-side file)</div>
                      <p className="text-[11px] text-white/50 leading-relaxed">
                        Values are sent to the API and stored in{" "}
                        <span className="font-mono text-white/70">HAP_CONNECTOR_SECRETS_PATH</span> — not in localStorage.
                        Leave fields blank to skip updating that key. Clear saved removes UI-stored keys only (not .env).
                      </p>
                      {envKeys.map((ev) => (
                        <label key={ev} className="block space-y-1">
                          <span className="font-mono text-[10px] text-white/50">{ev}</span>
                          <input
                            type={/(TOKEN|PASSWORD|SECRET)/i.test(ev) ? "password" : "text"}
                            autoComplete="off"
                            value={draft[ev] ?? ""}
                            onChange={(e) => setDraft((d) => ({ ...d, [ev]: e.target.value }))}
                            className="w-full text-xs px-2 py-1.5 rounded bg-black/40 border border-white/15 outline-none focus:border-hap-purpleHi/50"
                            placeholder="Paste value…"
                          />
                        </label>
                      ))}
                      {formError && <p className="text-red-400/90 text-[11px]">{formError}</p>}
                      <div className="flex flex-wrap gap-2 pt-1">
                        <button
                          type="button"
                          disabled={saving}
                          onClick={() => void saveFromUi()}
                          className="text-xs px-3 py-1.5 rounded-lg bg-hap-success/20 border border-hap-success/40 text-hap-success hover:bg-hap-success/30 disabled:opacity-50"
                        >
                          {saving ? "Saving…" : "Save"}
                        </button>
                        <button
                          type="button"
                          disabled={saving}
                          onClick={() => void clearSaved()}
                          className="text-xs px-3 py-1.5 rounded-lg bg-white/5 border border-white/15 text-white/70 hover:bg-white/10 disabled:opacity-50"
                        >
                          Clear saved
                        </button>
                      </div>
                    </div>
                  )}
                  {setup.steps && (
                    <ol className="list-decimal list-inside space-y-1 text-white/65">
                      {setup.steps.map((s, i) => (
                        <li key={i}>{s}</li>
                      ))}
                    </ol>
                  )}
                  {setup.extra_notes && (
                    <p className="text-white/55 border-t border-white/10 pt-2 leading-relaxed">{setup.extra_notes}</p>
                  )}
                  {setup.docs_url && (
                    <a
                      href={setup.docs_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-hap-purpleHi hover:underline"
                    >
                      Provider docs <ExternalLink className="w-3 h-3" />
                    </a>
                  )}
                  <div className="border-t border-white/10 pt-3 space-y-2">
                    {c.name === "desktop" && (
                      <p className="text-[11px] text-white/50 leading-relaxed">
                        There is no Save on this card: desktop bridge settings come from Docker Compose /{" "}
                        <span className="font-mono text-white/65">.env</span>, not Marketplace secrets. The browser
                        cannot start programs on your PC — run the bridge in a terminal, then use{" "}
                        <span className="text-white/70">Refresh status</span>.
                      </p>
                    )}
                    <div className="flex flex-wrap gap-2 items-center">
                      <button
                        type="button"
                        disabled={saving}
                        onClick={() => void onRefresh()}
                        className="text-xs px-3 py-1.5 rounded-lg bg-hap-purpleHi/20 border border-hap-purpleHi/45 text-hap-purpleHi hover:bg-hap-purpleHi/30 disabled:opacity-50 inline-flex items-center gap-1.5"
                      >
                        <RefreshCcw className="w-3.5 h-3.5" />
                        Refresh status
                      </button>
                      {c.name === "desktop" && (
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await navigator.clipboard.writeText(DESKTOP_BRIDGE_START_CMD);
                              setCopyNotice("Command copied — paste into a terminal at the repo root.");
                              window.setTimeout(() => setCopyNotice(null), 3500);
                            } catch {
                              setCopyNotice("Could not copy — run the command from the list above manually.");
                              window.setTimeout(() => setCopyNotice(null), 4000);
                            }
                          }}
                          className="text-xs px-3 py-1.5 rounded-lg bg-white/5 border border-white/15 text-white/80 hover:bg-white/10 inline-flex items-center gap-1.5"
                        >
                          <Clipboard className="w-3.5 h-3.5" />
                          Copy bridge command
                        </button>
                      )}
                    </div>
                    {copyNotice && <p className="text-[11px] text-hap-success/90">{copyNotice}</p>}
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-1">
        {c.actions.slice(0, open ? c.actions.length : 4).map((a) => {
          const risk = (a.risk_hint ?? "safe") as RiskHint;
          return (
            <span
              key={a.name}
              title={`${a.capability} · ${a.description}`}
              className={`text-[10px] px-2 py-0.5 rounded border ${RISK_BADGE[risk]}`}
            >
              {a.name}
            </span>
          );
        })}
        {!open && c.actions.length > 4 && (
          <button
            type="button"
            onClick={() => setOpen(true)}
            className="text-[10px] px-2 py-0.5 rounded bg-white/5 border border-white/10 text-white/60 hover:text-white"
          >
            +{c.actions.length - 4} more
          </button>
        )}
        {open && c.actions.length > 4 && (
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="text-[10px] px-2 py-0.5 rounded bg-white/5 border border-white/10 text-white/60 hover:text-white"
          >
            collapse
          </button>
        )}
      </div>
    </div>
  );
}
