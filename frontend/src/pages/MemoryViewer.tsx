import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Brain, Search, Upload, RefreshCcw, BookOpen, MessageCircle,
  Lightbulb, ListChecks, Layers, Sparkles,
} from "lucide-react";
import { api } from "../api/client";

type Kind = "episodic" | "semantic" | "task" | "conversation";

type Item = {
  id: string;
  kind: Kind;
  content: string;
  metadata?: Record<string, unknown>;
  source?: string | null;
  trust_score: number;
  created_at?: string | null;
  score?: number;
  rerank_score?: number;
};

type Stats = {
  total: number;
  by_kind: Partial<Record<Kind, number>>;
  top_sources: Array<{ source: string; count: number }>;
};

type Info = {
  embedder: { name: string; dim: number };
  reranker: { name: string };
  chunker: { default_size: number; default_overlap: number };
};

const KIND_BADGE: Record<Kind, string> = {
  semantic:     "border-hap-purple/40 bg-hap-purple/10 text-white",
  task:         "border-hap-mint/40 bg-hap-mint/10 text-white",
  episodic:     "border-hap-purpleHi/40 bg-hap-purpleHi/10 text-white",
  conversation: "border-white/20 bg-white/5 text-white/80",
};

const KIND_ICON: Record<Kind, typeof BookOpen> = {
  semantic: Lightbulb,
  task: ListChecks,
  episodic: BookOpen,
  conversation: MessageCircle,
};

export function MemoryViewer() {
  const [info, setInfo] = useState<Info | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [loading, setLoading] = useState(false);
  const [kindFilter, setKindFilter] = useState<Kind | "all">("all");

  // Search state
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"dense" | "hybrid">("hybrid");
  const [rerank, setRerank] = useState(true);
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<Item[]>([]);
  const [searchMeta, setSearchMeta] = useState<{ mode?: string; reranked_with?: string | null } | null>(null);

  // Ingest state
  const [ingestSource, setIngestSource] = useState("notes/manual");
  const [ingestKind, setIngestKind] = useState<Kind>("semantic");
  const [ingestBody, setIngestBody] = useState("");
  const [ingesting, setIngesting] = useState(false);
  const [ingestResult, setIngestResult] = useState<string>("");

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const [iRes, sRes, lRes] = await Promise.all([
        api<Info>("/api/memory/info"),
        api<Stats>("/api/memory/stats"),
        api<{ items: Item[] }>(
          `/api/memory/items?limit=100${kindFilter !== "all" ? `&kind=${kindFilter}` : ""}`,
        ),
      ]);
      setInfo(iRes);
      setStats(sRes);
      setItems(lRes.items);
    } finally {
      setLoading(false);
    }
  }, [kindFilter]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function runSearch() {
    if (!query.trim()) {
      setResults([]);
      setSearchMeta(null);
      return;
    }
    setSearching(true);
    try {
      const r = await api<{
        results: Item[];
        mode: string;
        reranked_with: string | null;
      }>("/api/memory/search", {
        method: "POST",
        body: JSON.stringify({
          query,
          mode,
          rerank,
          top_k: 8,
          candidate_pool: 30,
          kind: kindFilter === "all" ? undefined : kindFilter,
        }),
      });
      setResults(r.results);
      setSearchMeta({ mode: r.mode, reranked_with: r.reranked_with });
    } finally {
      setSearching(false);
    }
  }

  async function runIngest() {
    if (!ingestBody.trim() || !ingestSource.trim()) return;
    setIngesting(true);
    setIngestResult("");
    try {
      const r = await api<{ ok: boolean; chunks: number; ids: string[] }>(
        "/api/memory/ingest",
        {
          method: "POST",
          body: JSON.stringify({
            kind: ingestKind,
            content: ingestBody,
            source: ingestSource,
          }),
        },
      );
      setIngestResult(`Ingested ${r.chunks} chunk${r.chunks === 1 ? "" : "s"}`);
      setIngestBody("");
      refresh();
    } catch (e: any) {
      setIngestResult(`failed: ${e.message ?? e}`);
    } finally {
      setIngesting(false);
    }
  }

  const kindCounts = useMemo(() => stats?.by_kind ?? {}, [stats]);

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold neon-text flex items-center gap-2">
            <Brain className="w-5 h-5 text-hap-purpleHi" /> Memory
          </h1>
          <p className="text-sm text-white/60">
            Episodic &middot; Semantic &middot; Task &middot; Conversation
            {info && (
              <span className="ml-2 text-white/40">
                · embedder <span className="text-white/70">{info.embedder.name}</span>
                {" "}({info.embedder.dim}d) · reranker <span className="text-white/70">{info.reranker.name}</span>
              </span>
            )}
          </p>
        </div>
        <button
          onClick={refresh}
          disabled={loading}
          className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 hover:bg-white/10 disabled:opacity-50"
        >
          <RefreshCcw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      {/* Stat strip */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        <StatCard label="Total" value={stats?.total ?? 0} icon={Layers} active={kindFilter === "all"} onClick={() => setKindFilter("all")} />
        {(["semantic", "task", "episodic", "conversation"] as Kind[]).map((k) => (
          <StatCard
            key={k}
            label={k}
            value={kindCounts[k] ?? 0}
            icon={KIND_ICON[k]}
            active={kindFilter === k}
            onClick={() => setKindFilter(kindFilter === k ? "all" : k)}
          />
        ))}
      </div>

      {/* Search panel */}
      <div className="glass rounded-2xl p-4">
        <div className="flex items-center gap-2">
          <div className="relative flex-1">
            <Search className="w-3.5 h-3.5 absolute left-2 top-1/2 -translate-y-1/2 text-white/40" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && runSearch()}
              placeholder="Ask a question \u2014 hybrid search + cross-encoder rerank"
              className="w-full text-sm pl-7 pr-3 py-2 rounded-lg bg-white/5 border border-white/10 outline-none focus:border-hap-purpleHi/60"
            />
          </div>
          <div className="flex items-center gap-1 text-[11px]">
            {(["dense", "hybrid"] as const).map((m) => (
              <button
                key={m}
                onClick={() => setMode(m)}
                className={`px-2 py-1.5 rounded border ${
                  mode === m
                    ? "bg-hap-purple/30 border-hap-purple/60 text-white"
                    : "bg-white/5 border-white/10 text-white/60 hover:text-white"
                }`}
              >
                {m}
              </button>
            ))}
          </div>
          <label className="flex items-center gap-1 text-[11px] text-white/70 px-2">
            <input
              type="checkbox"
              checked={rerank}
              onChange={(e) => setRerank(e.target.checked)}
              className="accent-hap-purpleHi"
            />
            rerank
          </label>
          <button
            onClick={runSearch}
            disabled={searching}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-purple/30 border border-hap-purple/60 hover:bg-hap-purple/40 disabled:opacity-50"
          >
            <Sparkles className="w-3.5 h-3.5" />
            {searching ? "Searching\u2026" : "Search"}
          </button>
        </div>

        {results.length > 0 && (
          <div className="mt-3 space-y-2">
            {searchMeta && (
              <div className="text-[11px] text-white/50">
                {results.length} hits &middot; mode <span className="text-white/70">{searchMeta.mode}</span>
                {searchMeta.reranked_with && (
                  <> &middot; reranked with <span className="text-white/70">{searchMeta.reranked_with}</span></>
                )}
              </div>
            )}
            {results.map((r) => (
              <ResultRow key={r.id} item={r} highlight={query} />
            ))}
          </div>
        )}
      </div>

      {/* Ingest panel */}
      <div className="glass rounded-2xl p-4">
        <div className="text-xs uppercase tracking-wider text-white/50 mb-2 flex items-center gap-2">
          <Upload className="w-3.5 h-3.5" /> Ingest a document
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
          <input
            value={ingestSource}
            onChange={(e) => setIngestSource(e.target.value)}
            placeholder="source (e.g. confluence/sre-runbook)"
            className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10 sm:col-span-2"
          />
          <select
            value={ingestKind}
            onChange={(e) => setIngestKind(e.target.value as Kind)}
            className="text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
          >
            <option value="semantic">semantic</option>
            <option value="task">task</option>
            <option value="episodic">episodic</option>
            <option value="conversation">conversation</option>
          </select>
        </div>
        <textarea
          value={ingestBody}
          onChange={(e) => setIngestBody(e.target.value)}
          rows={4}
          placeholder="Paste a runbook, doc, or transcript. The chunker will split it sentence-aware and embed every chunk."
          className="mt-2 w-full text-xs px-3 py-2 rounded-lg bg-white/5 border border-white/10"
        />
        <div className="flex items-center gap-3 mt-2">
          <button
            onClick={runIngest}
            disabled={ingesting || !ingestBody.trim()}
            className="flex items-center gap-2 text-xs px-3 py-2 rounded-lg bg-hap-mint/20 border border-hap-mint/40 hover:bg-hap-mint/30 disabled:opacity-50"
          >
            <Upload className="w-3.5 h-3.5" />
            {ingesting ? "Ingesting\u2026" : "Ingest"}
          </button>
          {ingestResult && <div className="text-xs text-white/60">{ingestResult}</div>}
          {info && (
            <div className="ml-auto text-[10px] text-white/40">
              chunk {info.chunker.default_size} tok &middot; overlap {info.chunker.default_overlap}
            </div>
          )}
        </div>
      </div>

      {/* Items list */}
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <div className="text-xs uppercase tracking-wider text-white/50">
            Recent items {kindFilter !== "all" && `(${kindFilter})`}
          </div>
          {stats && stats.top_sources.length > 0 && (
            <div className="text-[10px] text-white/40 flex items-center gap-2">
              top sources:
              {stats.top_sources.slice(0, 4).map((s) => (
                <span key={s.source} className="px-1.5 py-0.5 rounded bg-white/5 border border-white/10">
                  {s.source} <span className="text-white/30">({s.count})</span>
                </span>
              ))}
            </div>
          )}
        </div>
        {items.length === 0 && !loading && (
          <div className="glass rounded-2xl p-6 text-center text-white/40 text-sm">
            No memory items yet. Ingest a document above or let an agent task complete to seed memory.
          </div>
        )}
        {items.map((it) => (
          <ItemRow key={it.id} item={it} />
        ))}
      </div>
    </div>
  );
}

function StatCard({
  label, value, icon: Icon, active, onClick,
}: {
  label: string; value: number; icon: typeof BookOpen;
  active?: boolean; onClick?: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className={`glass rounded-2xl p-3 text-left transition-colors border ${
        active
          ? "border-hap-purpleHi/60 bg-hap-purple/10"
          : "border-white/5 hover:border-white/20"
      }`}
    >
      <div className="flex items-center gap-2 text-[11px] uppercase tracking-wider text-white/60">
        <Icon className="w-3.5 h-3.5" /> {label}
      </div>
      <div className="text-2xl mt-1 neon-text">{value}</div>
    </button>
  );
}

function ItemRow({ item }: { item: Item }) {
  const Icon = KIND_ICON[item.kind] ?? Lightbulb;
  const meta = (item.metadata ?? {}) as Record<string, unknown>;
  const chunkInfo = (meta.chunk_index !== undefined && meta.chunk_total)
    ? `chunk ${Number(meta.chunk_index) + 1}/${meta.chunk_total}`
    : null;
  return (
    <div className={`rounded-2xl border p-4 ${KIND_BADGE[item.kind]}`}>
      <div className="flex items-center justify-between text-xs">
        <div className="flex items-center gap-2">
          <Icon className="w-3.5 h-3.5" />
          <span className="uppercase tracking-wider text-white/60">{item.kind}</span>
          {item.source && (
            <span className="font-mono text-[10px] text-white/50">{item.source}</span>
          )}
          {chunkInfo && (
            <span className="text-[10px] text-white/40">{chunkInfo}</span>
          )}
        </div>
        <span className="text-white/40">{fmt(item.created_at)}</span>
      </div>
      <div className="mt-1.5 text-sm whitespace-pre-wrap break-words">{item.content}</div>
    </div>
  );
}

function ResultRow({ item, highlight }: { item: Item; highlight: string }) {
  const Icon = KIND_ICON[item.kind] ?? Lightbulb;
  return (
    <div className="rounded-xl border border-white/10 bg-white/5 p-3">
      <div className="flex items-center justify-between text-[11px] text-white/50">
        <div className="flex items-center gap-2">
          <Icon className="w-3 h-3" />
          <span className="uppercase tracking-wider">{item.kind}</span>
          {item.source && <span className="font-mono">{item.source}</span>}
        </div>
        <div className="flex items-center gap-2">
          {item.rerank_score !== undefined && (
            <span className="text-amber-300">rerank {item.rerank_score.toFixed(3)}</span>
          )}
          {item.score !== undefined && (
            <span className="text-hap-purpleHi">score {item.score.toFixed(3)}</span>
          )}
        </div>
      </div>
      <div className="mt-1 text-sm">{highlightTerms(item.content, highlight)}</div>
    </div>
  );
}

function highlightTerms(text: string, query: string) {
  if (!query.trim()) return text;
  const terms = Array.from(new Set(query.toLowerCase().match(/\b[\w']+\b/g) ?? []));
  if (terms.length === 0) return text;
  const re = new RegExp(`(${terms.map(escapeRe).join("|")})`, "ig");
  const parts = text.split(re);
  return parts.map((p, i) =>
    re.test(p) ? <mark key={i} className="bg-hap-purpleHi/30 text-white px-0.5 rounded">{p}</mark> : <span key={i}>{p}</span>,
  );
}

function escapeRe(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function fmt(iso: string | null | undefined): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}
