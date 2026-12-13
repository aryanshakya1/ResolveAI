import { useEffect, useState } from "react";
import { BookOpen, Plus, Search, ShieldAlert } from "lucide-react";
import { api } from "../api";
import type { User } from "../types";

interface KnowledgeRulesProps {
  currentUser: User;
}

export default function KnowledgeRules({ currentUser }: KnowledgeRulesProps) {
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [items, setItems] = useState<
    {
      id: string;
      kind: string;
      title: string;
      content: string;
      domain_tags: string[];
      status: string;
      trust_score: number;
      updated_at: string;
    }[]
  >([]);
  const [rules, setRules] = useState<
    {
      id: string;
      rule_key: string;
      category: string;
      title: string;
      rule_text: string;
      enforcement_level: string;
      domain_tags: string[];
      is_active: boolean;
    }[]
  >([]);
  const [feedback, setFeedback] = useState<
    {
      id: string;
      target_type: string;
      is_correct: boolean;
      feedback_label: string;
      correction_note: string;
      submitted_by_name: string;
      created_at: string;
    }[]
  >([]);

  const [showAdd, setShowAdd] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newKind, setNewKind] = useState("product_doc");
  const [newContent, setNewContent] = useState("");
  const [newTags, setNewTags] = useState("");
  const [error, setError] = useState<string | null>(null);

  async function load(q = query, st = statusFilter) {
    setError(null);
    try {
      const [kb, fb] = await Promise.all([
        api.searchKnowledge({ q: q || undefined, status: st || undefined }),
        api.listFeedback(),
      ]);
      setItems(kb.items);
      setRules(kb.org_rules);
      setFeedback(fb.feedback);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load knowledge");
    }
  }

  useEffect(() => {
    void load("", "");
  }, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api.createKnowledge({
        kind: newKind,
        title: newTitle,
        content: newContent,
        domain_tags: newTags.split(",").map((t) => t.trim()).filter(Boolean),
        status: "active",
      });
      setShowAdd(false);
      setNewTitle("");
      setNewContent("");
      setNewTags("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create knowledge item");
    }
  }

  const canManageKb = currentUser.role !== "requester";

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-2.5">
          <BookOpen className="w-5 h-5 text-emerald-400" />
          <div>
            <h2 className="text-lg font-semibold text-slate-100">
              Knowledge Library, Org Rules &amp; Feedback
            </h2>
            <p className="text-xs text-slate-400">
              Powered by SQLite FTS5 (BM25) + metadata filtering. Human feedback is stored as persistent knowledge (no auto-retraining).
            </p>
          </div>
        </div>
        {canManageKb && (
          <button
            type="button"
            onClick={() => setShowAdd(!showAdd)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 px-3 py-1.5 text-xs font-medium text-white"
          >
            <Plus className="w-3.5 h-3.5" />
            Add Document
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {showAdd && (
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3 text-xs"
        >
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
            <input
              required
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="Document title"
              className="md:col-span-2 rounded border border-slate-700 bg-slate-950 px-3 py-1.5"
            />
            <select
              value={newKind}
              onChange={(e) => setNewKind(e.target.value)}
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5"
            >
              <option value="product_doc">product_doc</option>
              <option value="resolved_bug">resolved_bug</option>
              <option value="historical_prd">historical_prd</option>
              <option value="runbook">runbook</option>
            </select>
          </div>
          <textarea
            required
            rows={3}
            value={newContent}
            onChange={(e) => setNewContent(e.target.value)}
            placeholder="Content..."
            className="w-full rounded border border-slate-700 bg-slate-950 p-2"
          />
          <div className="flex gap-2">
            <input
              value={newTags}
              onChange={(e) => setNewTags(e.target.value)}
              placeholder="Comma-separated tags (e.g., dashboard, payments)"
              className="flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-1.5"
            />
            <button type="submit" className="rounded bg-emerald-600 px-4 py-1.5 text-white font-medium">
              Save
            </button>
          </div>
        </form>
      )}

      {/* Search bar */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void load();
        }}
        className="flex gap-2 text-xs"
      >
        <div className="relative flex-1">
          <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3 top-2.5" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search FTS5 knowledge index (e.g., dialer, whatsapp, settlement)..."
            className="w-full rounded-lg border border-slate-700 bg-slate-900 pl-9 pr-3 py-2 text-slate-100"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            void load(query, e.target.value);
          }}
          className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-slate-200"
        >
          <option value="">All statuses</option>
          <option value="active">active</option>
          <option value="superseded">superseded</option>
          <option value="archived">archived</option>
        </select>
        <button
          type="submit"
          className="rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-4 py-2 text-slate-200"
        >
          Search
        </button>
      </form>

      {/* Org Rules */}
      <div className="space-y-2">
        <h3 className="text-sm font-medium text-slate-200 flex items-center gap-1.5">
          <ShieldAlert className="w-4 h-4 text-rose-400" />
          Organisation Business &amp; Compliance Rules ({rules.length})
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {rules.map((r) => (
            <div
              key={r.id}
              className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5 text-xs space-y-1.5"
            >
              <div className="flex justify-between font-mono">
                <span className="text-sky-300">{r.rule_key}</span>
                <span
                  className={`px-1.5 py-0.5 rounded text-[10px] ${
                    r.enforcement_level === "mandatory"
                      ? "bg-rose-500/15 text-rose-300"
                      : "bg-slate-800 text-slate-300"
                  }`}
                >
                  {r.enforcement_level}
                </span>
              </div>
              <div className="font-medium text-slate-100">{r.title}</div>
              <div className="text-slate-400">{r.rule_text}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Knowledge Items */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="space-y-2">
          <h3 className="text-sm font-medium text-slate-200">
            Knowledge Documents ({items.length})
          </h3>
          <div className="space-y-2">
            {items.map((k) => (
              <div
                key={k.id}
                className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5 text-xs space-y-1.5"
              >
                <div className="flex justify-between items-center">
                  <span className="font-mono text-violet-300">{k.kind}</span>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[10px] text-slate-400">
                      trust: {k.trust_score}
                    </span>
                    <span
                      className={`font-mono text-[10px] px-1.5 py-0.5 rounded ${
                        k.status === "active"
                          ? "bg-emerald-500/15 text-emerald-300"
                          : "bg-amber-500/15 text-amber-300"
                      }`}
                    >
                      {k.status}
                    </span>
                  </div>
                </div>
                <div className="font-medium text-slate-100">{k.title}</div>
                <div className="text-slate-300">{k.content}</div>
                {canManageKb && k.status === "active" && (
                  <div className="pt-1 flex gap-2">
                    <button
                      type="button"
                      onClick={() => void api.updateKnowledgeStatus(k.id, "superseded").then(() => load())}
                      className="text-[11px] text-amber-300 hover:underline"
                    >
                      Mark Superseded
                    </button>
                    <button
                      type="button"
                      onClick={() => void api.updateKnowledgeStatus(k.id, "archived").then(() => load())}
                      className="text-[11px] text-slate-400 hover:underline"
                    >
                      Archive
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Human Feedback Log */}
        <div className="space-y-2">
          <h3 className="text-sm font-medium text-slate-200">
            Persistent Human Feedback ({feedback.length})
          </h3>
          {feedback.length === 0 ? (
            <p className="text-xs text-slate-500">
              No human feedback recorded yet. Submit feedback from any case in AI Workspace.
            </p>
          ) : (
            <div className="space-y-2">
              {feedback.map((f) => (
                <div
                  key={f.id}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-xs space-y-1"
                >
                  <div className="flex justify-between font-mono">
                    <span className={f.is_correct ? "text-emerald-300" : "text-rose-300"}>
                      {f.feedback_label}
                    </span>
                    <span className="text-slate-500">{f.submitted_by_name}</span>
                  </div>
                  <div className="text-slate-200">{f.correction_note}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
