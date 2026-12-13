import { useEffect, useState } from "react";
import { CheckCircle2, Edit3, GitCompare, MessageSquarePlus, ShieldAlert } from "lucide-react";
import { api } from "../api";
import type {
  PrdVersionItem,
  RequirementConflictItem,
  RequirementDecisionItem,
  User,
} from "../types";

interface PrdConflictPanelProps {
  caseId: string;
  currentUser: User;
  onUpdated: () => void;
}

export default function PrdConflictPanel({
  caseId,
  currentUser,
  onUpdated,
}: PrdConflictPanelProps) {
  const [prds, setPrds] = useState<PrdVersionItem[]>([]);
  const [decisions, setDecisions] = useState<RequirementDecisionItem[]>([]);
  const [conflicts, setConflicts] = useState<RequirementConflictItem[]>([]);
  const [selectedVerIdx, setSelectedVerIdx] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [editing, setEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editSections, setEditSections] = useState<Record<string, string>>({});
  const [changeSummary, setChangeSummary] = useState("");

  const [diffResult, setDiffResult] = useState<
    { section: string; label: string; changed: boolean; unified_diff: string }[] | null
  >(null);

  const [commentText, setCommentText] = useState("");
  const [commentSection, setCommentSection] = useState("general");

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getCasePrds(caseId);
      setPrds(res.prds);
      setDecisions(res.decisions);
      setConflicts(res.conflicts);
      setSelectedVerIdx(0);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load PRDs");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, [caseId]);

  const activePrd = prds[selectedVerIdx] ?? null;
  const canManagePrd = currentUser.role === "product_manager" || currentUser.role === "admin";

  function startEdit() {
    if (!activePrd) return;
    setEditTitle(activePrd.title);
    setEditSections({ ...activePrd.sections });
    setChangeSummary("");
    setEditing(true);
  }

  async function handleSaveEdit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await api.editPrd(caseId, {
        title: editTitle,
        sections: editSections,
        change_summary: changeSummary || "Manual PM revision",
      });
      setEditing(false);
      await load();
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save new PRD version");
    }
  }

  async function handleCompareWithPrev() {
    if (!activePrd || selectedVerIdx + 1 >= prds.length) return;
    const prev = prds[selectedVerIdx + 1];
    try {
      const res = await api.diffPrd(activePrd.id, prev.id);
      setDiffResult(res.sections.filter((s) => s.changed));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Diff failed");
    }
  }

  async function handleApprovePrd() {
    if (!activePrd) return;
    setError(null);
    try {
      await api.approvePrd(activePrd.id, "Approved 17-section PRD");
      await load();
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    }
  }

  async function handleAddComment(e: React.FormEvent) {
    e.preventDefault();
    if (!activePrd || !commentText.trim()) return;
    try {
      await api.addPrdComment(activePrd.id, commentSection, commentText.trim());
      setCommentText("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Comment failed");
    }
  }

  if (loading) {
    return <div className="text-xs text-slate-400">Loading PRD &amp; Decision Ledger...</div>;
  }

  return (
    <div className="space-y-4 text-xs">
      {error && (
        <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2 text-rose-300">
          {error}
        </div>
      )}

      {/* Conflicts */}
      {conflicts.length > 0 && (
        <div className="space-y-2">
          <div className="font-semibold text-amber-300 flex items-center gap-1.5">
            <ShieldAlert className="w-3.5 h-3.5" />
            Stakeholder Conflicts ({conflicts.length})
          </div>
          {conflicts.map((cf) => (
            <div
              key={cf.id}
              className="rounded-lg border border-amber-500/40 bg-amber-500/5 p-2.5 space-y-1.5"
            >
              <div className="flex justify-between font-mono">
                <span className="text-amber-300">{cf.conflict_key}</span>
                <span className="text-slate-400">{cf.status}</span>
              </div>
              <div className="text-slate-300">
                <span className="text-slate-500">Existing: </span>
                {cf.analysis.existing_statement}
              </div>
              <div className="text-slate-300">
                <span className="text-slate-500">Conflicting ({cf.conflicting_stakeholder_name}): </span>
                {cf.conflicting_statement}
              </div>
              {cf.analysis.mandatory_rule_key && (
                <div className="text-[11px] text-rose-300 font-mono">
                  Enforced Rule: {cf.analysis.mandatory_rule_key}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Decision Ledger */}
      <div className="space-y-1.5">
        <div className="font-medium text-slate-300">Decision Ledger ({decisions.length})</div>
        {decisions.length === 0 ? (
          <p className="text-slate-500">No requirement decisions recorded yet.</p>
        ) : (
          decisions.map((d) => (
            <div
              key={d.id}
              className="rounded border border-slate-800 bg-slate-950/60 p-2 space-y-0.5"
            >
              <div className="flex justify-between font-mono">
                <span className="text-sky-300">
                  {d.decision_key} · {d.topic}
                </span>
                <span
                  className={
                    d.status === "agreed"
                      ? "text-emerald-300"
                      : d.status === "conflicted"
                      ? "text-amber-300"
                      : "text-slate-500"
                  }
                >
                  {d.status}
                </span>
              </div>
              <div className="text-slate-200">{d.statement}</div>
            </div>
          ))
        )}
      </div>

      {/* PRD Viewer / Editor / Diff */}
      {!activePrd ? (
        <p className="text-slate-500">No 17-section PRD generated yet.</p>
      ) : (
        <div className="space-y-3 border-t border-slate-800 pt-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <div className="font-semibold text-slate-100">{activePrd.title}</div>
              <div className="text-[11px] text-slate-400">
                v{activePrd.version_number} · {activePrd.status} · {activePrd.change_summary}
              </div>
            </div>
            <select
              value={selectedVerIdx}
              onChange={(e) => {
                setSelectedVerIdx(Number(e.target.value));
                setDiffResult(null);
              }}
              className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px]"
            >
              {prds.map((p, idx) => (
                <option key={p.id} value={idx}>
                  v{p.version_number} ({p.status})
                </option>
              ))}
            </select>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {canManagePrd && !editing && (
              <button
                type="button"
                onClick={startEdit}
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 hover:bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200"
              >
                <Edit3 className="w-3 h-3" />
                Edit (New Version)
              </button>
            )}
            {selectedVerIdx + 1 < prds.length && (
              <button
                type="button"
                onClick={() => void handleCompareWithPrev()}
                className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 hover:bg-slate-800 px-2.5 py-1 text-[11px] text-sky-300"
              >
                <GitCompare className="w-3 h-3" />
                Diff vs v{prds[selectedVerIdx + 1].version_number}
              </button>
            )}
            {canManagePrd && activePrd.status !== "approved" && (
              <button
                type="button"
                onClick={() => void handleApprovePrd()}
                className="inline-flex items-center gap-1 rounded bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 text-[11px] font-medium text-white"
              >
                <CheckCircle2 className="w-3 h-3" />
                Approve PRD
              </button>
            )}
          </div>

          {diffResult && (
            <div className="rounded border border-sky-500/30 bg-sky-500/5 p-2.5 space-y-2">
              <div className="font-medium text-sky-300">
                Changed Sections ({diffResult.length})
              </div>
              {diffResult.map((d) => (
                <pre
                  key={d.section}
                  className="rounded bg-slate-950 p-2 font-mono text-[10px] text-slate-300 overflow-x-auto"
                >
                  {d.unified_diff}
                </pre>
              ))}
            </div>
          )}

          {editing ? (
            <form onSubmit={(e) => void handleSaveEdit(e)} className="space-y-2">
              <input
                type="text"
                required
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
              />
              <input
                type="text"
                required
                value={changeSummary}
                onChange={(e) => setChangeSummary(e.target.value)}
                placeholder="Reason for this PRD revision..."
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
              />
              {Object.entries(editSections).map(([k, val]) => (
                <div key={k} className="space-y-0.5">
                  <label className="text-[10px] font-mono text-slate-400">{k}</label>
                  <textarea
                    rows={2}
                    value={val}
                    onChange={(e) =>
                      setEditSections((prev) => ({ ...prev, [k]: e.target.value }))
                    }
                    className="w-full rounded border border-slate-700 bg-slate-950 p-1.5 text-[11px] text-slate-200"
                  />
                </div>
              ))}
              <div className="flex gap-2">
                <button
                  type="submit"
                  className="rounded bg-emerald-600 px-3 py-1 text-xs text-white"
                >
                  Save New Version
                </button>
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="rounded border border-slate-700 px-3 py-1 text-xs text-slate-300"
                >
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <div className="space-y-2 max-h-80 overflow-y-auto pr-1">
              {Object.entries(activePrd.sections).map(([key, val]) => (
                <div
                  key={key}
                  className="rounded border border-slate-800 bg-slate-950/60 p-2 space-y-0.5"
                >
                  <div className="font-mono text-[10px] text-violet-300">{key}</div>
                  <div className="text-slate-200 whitespace-pre-wrap">{val}</div>
                </div>
              ))}
            </div>
          )}

          {/* Stakeholder Comments */}
          <div className="space-y-2 pt-2 border-t border-slate-800">
            <div className="font-medium text-slate-300">
              Stakeholder Comments ({activePrd.comments.length})
            </div>
            {activePrd.comments.map((cm) => (
              <div key={cm.id} className="rounded border border-slate-800 bg-slate-950/50 p-2">
                <div className="text-[10px] text-slate-400">
                  {cm.author_name} ({cm.author_role}) · section: {cm.section}
                </div>
                <div className="text-slate-200 mt-0.5">{cm.comment_text}</div>
              </div>
            ))}
            <form onSubmit={(e) => void handleAddComment(e)} className="flex gap-1.5">
              <input
                type="text"
                value={commentSection}
                onChange={(e) => setCommentSection(e.target.value)}
                placeholder="section"
                className="w-24 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px]"
              />
              <input
                type="text"
                value={commentText}
                onChange={(e) => setCommentText(e.target.value)}
                placeholder="Add stakeholder comment..."
                className="flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px]"
              />
              <button
                type="submit"
                className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-emerald-300"
              >
                <MessageSquarePlus className="w-3.5 h-3.5" />
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
