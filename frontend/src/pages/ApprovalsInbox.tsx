import { useEffect, useState } from "react";
import { AlertOctagon, CheckCircle2, ShieldAlert, XCircle } from "lucide-react";
import { api } from "../api";
import type { ApprovalItem, User } from "../types";

interface ApprovalsInboxProps {
  currentUser: User;
  onSelectCase: (caseId: string) => void;
}

export default function ApprovalsInbox({ currentUser, onSelectCase }: ApprovalsInboxProps) {
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [resTypes, setResTypes] = useState<Record<string, string>>({});

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listApprovals();
      setApprovals(res.approvals);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load approvals");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleApprove(ap: ApprovalItem) {
    setBusyId(ap.id);
    setError(null);
    try {
      if (ap.gate_type === "resolve_conflict") {
        const chosenType = resTypes[ap.id] || "compromise";
        const note =
          notes[ap.id]?.trim() ||
          "Approved compliant CSV download with masked phone numbers and zero PAN/KYC exposure per RULE-PRIV-PII.";
        await api.approveGate(ap.id, {
          resolution_type: chosenType,
          resolution_note: note,
        });
      } else {
        await api.approveGate(ap.id, {
          comment: notes[ap.id]?.trim() || "Approved",
        });
      }
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approval failed");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReject(ap: ApprovalItem) {
    setBusyId(ap.id);
    setError(null);
    try {
      await api.rejectGate(ap.id, notes[ap.id]?.trim() || "Rejected during review");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rejection failed");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="p-6 space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-slate-100">
          Human-in-the-Loop Approvals &amp; Conflict Resolution
        </h2>
        <p className="text-xs text-slate-400">
          Mandatory privacy &amp; compliance rules (RULE-PRIV-PII, RULE-COMP-1900) cannot be bypassed
          by any stakeholder or administrator approval.
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-300">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-xs text-slate-400">Loading approval queue...</div>
      ) : approvals.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-500">
          No approval gates created yet.
        </div>
      ) : (
        <div className="space-y-4">
          {approvals.map((ap) => {
            const canDecide =
              ap.status === "pending" &&
              (currentUser.role === ap.required_role || currentUser.role === "admin");

            return (
              <div
                key={ap.id}
                className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3"
              >
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2 text-xs">
                      <span className="font-mono text-amber-300">{ap.gate_type}</span>
                      <span className="text-slate-500">·</span>
                      <button
                        type="button"
                        onClick={() => onSelectCase(ap.case_id)}
                        className="font-mono text-emerald-400 hover:underline"
                      >
                        {ap.case_key}
                      </button>
                      <span className="text-slate-400">({ap.case_title})</span>
                    </div>
                    <p className="text-sm font-medium text-slate-100 mt-1">{ap.summary}</p>
                  </div>
                  <span
                    className={`text-[11px] font-mono px-2.5 py-0.5 rounded-full border ${
                      ap.status === "approved"
                        ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                        : ap.status === "rejected"
                        ? "border-rose-500/40 bg-rose-500/15 text-rose-300"
                        : "border-amber-500/40 bg-amber-500/15 text-amber-300"
                    }`}
                  >
                    {ap.status} · req: {ap.required_role}
                  </span>
                </div>

                {ap.conflict && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-3 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-amber-300 flex items-center gap-1.5">
                        <AlertOctagon className="w-4 h-4" />
                        Stakeholder Conflict {ap.conflict.conflict_key}
                      </span>
                      {ap.conflict.analysis.mandatory_rule_key && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-500/15 border border-rose-500/40 text-rose-300 font-mono text-[11px]">
                          <ShieldAlert className="w-3 h-3" />
                          Mandatory Rule: {ap.conflict.analysis.mandatory_rule_key}
                        </span>
                      )}
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      <div className="rounded border border-slate-800 bg-slate-900/70 p-2.5 space-y-1">
                        <div className="text-[11px] text-sky-300 font-medium">
                          {ap.conflict.existing_stakeholder ?? "Stakeholder A"} (
                          {ap.conflict.existing_decision_key})
                        </div>
                        <div className="text-slate-200">{ap.conflict.existing_statement}</div>
                      </div>
                      <div className="rounded border border-slate-800 bg-slate-900/70 p-2.5 space-y-1">
                        <div className="text-[11px] text-amber-300 font-medium">
                          {ap.conflict.conflicting_stakeholder} (Conflicting Input)
                        </div>
                        <div className="text-slate-200">{ap.conflict.conflicting_statement}</div>
                      </div>
                    </div>

                    {ap.status === "pending" && (
                      <div className="space-y-2 pt-1">
                        <div className="text-[11px] text-slate-400">Select Resolution Option:</div>
                        {ap.conflict.analysis.options.map((opt) => (
                          <label
                            key={opt.resolution_type}
                            className={`flex items-start gap-2 rounded border p-2 cursor-pointer ${
                              opt.compliant
                                ? "border-slate-700 bg-slate-900/50"
                                : "border-rose-500/30 bg-rose-500/5 opacity-75"
                            }`}
                          >
                            <input
                              type="radio"
                              name={`res_${ap.id}`}
                              value={opt.resolution_type}
                              checked={(resTypes[ap.id] || "compromise") === opt.resolution_type}
                              onChange={() =>
                                setResTypes((prev) => ({ ...prev, [ap.id]: opt.resolution_type }))
                              }
                            />
                            <div>
                              <div className="text-slate-200">{opt.label}</div>
                              {!opt.compliant && opt.blocked_reason && (
                                <div className="text-[11px] text-rose-400">
                                  Non-compliant: {opt.blocked_reason} (Blocked by backend policy)
                                </div>
                              )}
                            </div>
                          </label>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {ap.status === "pending" ? (
                  canDecide ? (
                    <div className="flex flex-col sm:flex-row gap-2 pt-1">
                      <input
                        type="text"
                        value={notes[ap.id] || ""}
                        onChange={(e) =>
                          setNotes((prev) => ({ ...prev, [ap.id]: e.target.value }))
                        }
                        placeholder={
                          ap.gate_type === "resolve_conflict"
                            ? "Resolution note (e.g., Export masked CSV excluding PAN/KYC per RULE-PRIV-PII)"
                            : "Optional approval/rejection note..."
                        }
                        className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
                      />
                      <button
                        type="button"
                        disabled={busyId === ap.id}
                        onClick={() => void handleApprove(ap)}
                        className="inline-flex items-center justify-center gap-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 px-3 py-1.5 text-xs font-medium text-white"
                      >
                        <CheckCircle2 className="w-3.5 h-3.5" />
                        Approve
                      </button>
                      <button
                        type="button"
                        disabled={busyId === ap.id}
                        onClick={() => void handleReject(ap)}
                        className="inline-flex items-center justify-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 px-3 py-1.5 text-xs text-rose-300"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        Reject
                      </button>
                    </div>
                  ) : (
                    <div className="text-xs text-amber-300">
                      Requires role <span className="font-mono">{ap.required_role}</span> or{" "}
                      <span className="font-mono">admin</span> (your role: {currentUser.role}).
                    </div>
                  )
                ) : (
                  <div className="text-xs text-slate-400">
                    Decided by {ap.decided_by_name ?? "Reviewer"}: {ap.decision_note}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
