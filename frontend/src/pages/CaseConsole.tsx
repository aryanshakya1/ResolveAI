import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Cpu,
  FileCode2,
  FileText,
  GitBranch,
  GitMerge,
  MessageSquare,
  Play,
  Plus,
  Send,
  Wrench,
  XCircle,
} from "lucide-react";
import { api } from "../api";
import PrdConflictPanel from "../components/PrdConflictPanel";
import type { CaseDetail, CaseSummary, User } from "../types";

interface CaseConsoleProps {
  currentUser: User;
  selectedCaseId: string | null;
  onSelectCase: (id: string) => void;
}

const SUGGESTED_PROMPTS = [
  "The collection dashboard is showing incorrect numbers.",
  "We need AI to improve agent productivity.",
  "The system is not allowing agents to call customers after 7 PM. Please fix this.",
  "Customers making partial payments are not receiving WhatsApp confirmation messages.",
];

export default function CaseConsole({
  currentUser,
  selectedCaseId,
  onSelectCase,
}: CaseConsoleProps) {
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [detail, setDetail] = useState<CaseDetail | null>(null);
  const [agentStatus, setAgentStatus] = useState<{
    provider: string;
    is_replay_mode: boolean;
    model_fast: string;
  } | null>(null);
  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [newDesc, setNewDesc] = useState("");
  const [newTitle, setNewTitle] = useState("");
  const [newPriority, setNewPriority] = useState("medium");
  const [showNewModal, setShowNewModal] = useState(false);
  const [creating, setCreating] = useState(false);

  const [messageInput, setMessageInput] = useState("");
  const [sending, setSending] = useState(false);
  const [runningAgent, setRunningAgent] = useState(false);
  const [prBusy, setPrBusy] = useState<string | null>(null);
  const [valNote, setValNote] = useState("");
  const [fbNote, setFbNote] = useState("");
  const [rightTab, setRightTab] = useState<"context" | "prd" | "investigation" | "traces" | "timeline">(
    "context"
  );

  async function refreshCases(autoPick = true) {
    setLoadingList(true);
    try {
      const res = await api.listCases();
      setCases(res.cases);
      if (autoPick && !selectedCaseId && res.cases.length > 0) {
        onSelectCase(res.cases[0].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load cases");
    } finally {
      setLoadingList(false);
    }
  }

  async function loadCaseDetail(caseId: string) {
    setLoadingDetail(true);
    setError(null);
    try {
      const res = await api.getCase(caseId);
      setDetail(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load case details");
      setDetail(null);
    } finally {
      setLoadingDetail(false);
    }
  }

  useEffect(() => {
    void refreshCases(true);
    api.agentStatus().then(setAgentStatus).catch(() => {});
  }, []);

  useEffect(() => {
    if (selectedCaseId) {
      void loadCaseDetail(selectedCaseId);
    }
  }, [selectedCaseId]);

  async function handleCreateCase(e: React.FormEvent) {
    e.preventDefault();
    if (!newDesc.trim()) return;
    setError(null);
    setCreating(true);
    try {
      const res = await api.createCase({
        title: newTitle.trim() || undefined,
        description: newDesc.trim(),
        priority: newPriority,
        run_agent: true,
      });
      setShowNewModal(false);
      setNewTitle("");
      setNewDesc("");
      await refreshCases(false);
      onSelectCase(res.case.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create request");
    } finally {
      setCreating(false);
    }
  }

  async function handleSendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedCaseId || !messageInput.trim()) return;
    setSending(true);
    setError(null);
    try {
      await api.postMessage(selectedCaseId, messageInput.trim(), true);
      setMessageInput("");
      await loadCaseDetail(selectedCaseId);
      await refreshCases(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send message");
    } finally {
      setSending(false);
    }
  }

  async function handleManualRun() {
    if (!selectedCaseId) return;
    setRunningAgent(true);
    setError(null);
    try {
      await api.runAgent(selectedCaseId);
      await loadCaseDetail(selectedCaseId);
      await refreshCases(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Agent run failed");
    } finally {
      setRunningAgent(false);
    }
  }

  async function handleStatusChange(newStatus: string) {
    if (!selectedCaseId) return;
    try {
      await api.updateCase(selectedCaseId, { status: newStatus });
      await loadCaseDetail(selectedCaseId);
      await refreshCases(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Status update failed");
    }
  }

  async function handleApprovePr(prId: string) {
    if (!selectedCaseId) return;
    setPrBusy(prId);
    setError(null);
    try {
      await api.approveMergePr(prId, "Approved & merged after reviewing diff and pytest results.");
      await loadCaseDetail(selectedCaseId);
      await refreshCases(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to merge PR");
    } finally {
      setPrBusy(null);
    }
  }

  async function handleRejectPr(prId: string) {
    if (!selectedCaseId) return;
    setPrBusy(prId);
    setError(null);
    try {
      await api.rejectPr(prId, "Rejected during review.");
      await loadCaseDetail(selectedCaseId);
      await refreshCases(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to reject PR");
    } finally {
      setPrBusy(null);
    }
  }

  async function handleValidateDelivery(confirmed: boolean) {
    if (!selectedCaseId) return;
    setError(null);
    try {
      await api.validateDelivery(
        selectedCaseId,
        confirmed,
        valNote.trim() || (confirmed ? "Confirmed working by requester" : "Issue still persists after delivery")
      );
      setValNote("");
      await loadCaseDetail(selectedCaseId);
      await refreshCases(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Validation failed");
    }
  }

  async function handleSubmitFeedback(isCorrect: boolean) {
    if (!selectedCaseId || !fbNote.trim()) return;
    setError(null);
    try {
      await api.submitFeedback({
        case_id: selectedCaseId,
        target_type: "classification",
        target_id: detail?.case.id ?? selectedCaseId,
        is_correct: isCorrect,
        feedback_label: isCorrect ? "correct_decision" : "incorrect_classification",
        correction_note: fbNote.trim(),
      });
      setFbNote("");
      await loadCaseDetail(selectedCaseId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Feedback failed");
    }
  }

  const canManageCase = currentUser.role !== "requester";
  const canApprovePr = currentUser.role === "engineer" || currentUser.role === "admin";
  const escalationTickets = detail?.tickets.filter((t) => t.escalation_dossier) ?? [];

  return (
    <div className="h-[calc(100vh-3.5rem)] flex overflow-hidden">
      {/* Left Case List */}
      <div className="w-68 border-r border-slate-800 bg-slate-900/50 flex flex-col">
        <div className="p-3 border-b border-slate-800 flex items-center justify-between">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Requests ({cases.length})
          </span>
          <button
            type="button"
            onClick={() => setShowNewModal(true)}
            className="inline-flex items-center gap-1 rounded-md bg-emerald-600 hover:bg-emerald-500 px-2.5 py-1 text-xs font-medium text-white"
          >
            <Plus className="w-3.5 h-3.5" />
            New
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1.5">
          {loadingList ? (
            <div className="text-xs text-slate-500 p-3">Loading requests...</div>
          ) : cases.length === 0 ? (
            <div className="text-xs text-slate-500 p-3 space-y-2">
              <p>No requests yet.</p>
              <button
                type="button"
                onClick={() => setShowNewModal(true)}
                className="text-emerald-400 hover:underline"
              >
                Create your first request →
              </button>
            </div>
          ) : (
            cases.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => onSelectCase(c.id)}
                className={`w-full text-left rounded-lg p-2.5 border transition-colors ${
                  c.id === selectedCaseId
                    ? "border-emerald-500/50 bg-emerald-500/10"
                    : "border-transparent hover:bg-slate-800/60"
                }`}
              >
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-mono text-emerald-400">{c.case_key}</span>
                  <span className="text-slate-400">{c.status}</span>
                </div>
                <div className="text-xs font-medium text-slate-200 line-clamp-2 mt-1">
                  {c.title}
                </div>
                <div className="text-[11px] text-slate-500 mt-1">
                  {c.current_category ?? "unclassified"} · {c.priority}
                </div>
              </button>
            ))
          )}
        </div>
      </div>

      {/* Center Conversation */}
      <div className="flex-1 flex flex-col bg-slate-950 min-w-0">
        {agentStatus && (
          <div
            className={`px-4 py-1.5 border-b text-[11px] flex items-center justify-between ${
              agentStatus.is_replay_mode
                ? "bg-amber-500/10 border-amber-500/30 text-amber-300"
                : "bg-emerald-500/10 border-emerald-500/30 text-emerald-300"
            }`}
          >
            <span className="flex items-center gap-1.5">
              <Cpu className="w-3.5 h-3.5" />
              {agentStatus.is_replay_mode
                ? "Replay Mode Active (No external LLM API key configured — executing real ToolRegistry, CollectOps DB/Git/Pytest)"
                : `Live LLM Active: ${agentStatus.provider} (${agentStatus.model_fast})`}
            </span>
          </div>
        )}

        {error && (
          <div className="m-3 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            {error}
          </div>
        )}

        {!selectedCaseId || !detail ? (
          <div className="flex-1 flex items-center justify-center p-6 text-center">
            <div className="max-w-md space-y-3">
              <MessageSquare className="w-8 h-8 text-slate-600 mx-auto" />
              <h3 className="text-sm font-medium text-slate-300">
                {loadingDetail ? "Loading request workspace..." : "Select or create a request"}
              </h3>
              <p className="text-xs text-slate-500">
                Describe any product or engineering problem in natural language. ResolveAI
                dynamically gathers context, investigates logs/DB/code, and proposes safe fixes or PRDs.
              </p>
              <button
                type="button"
                onClick={() => setShowNewModal(true)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 px-3.5 py-2 text-xs font-medium text-white"
              >
                <Plus className="w-4 h-4" />
                New Request
              </button>
            </div>
          </div>
        ) : (
          <>
            <div className="px-5 py-3 border-b border-slate-800 flex items-center justify-between bg-slate-900/40 gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-xs text-emerald-400">
                    {detail.case.case_key}
                  </span>
                  <h2 className="text-sm font-semibold text-slate-100 truncate">
                    {detail.case.title}
                  </h2>
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  Created by {detail.case.created_by_name} · Mode: {detail.case.current_mode}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={runningAgent}
                  onClick={() => void handleManualRun()}
                  className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 hover:bg-emerald-500/25 px-2.5 py-1 text-xs font-medium text-emerald-300 disabled:opacity-50"
                >
                  <Play className="w-3 h-3" />
                  {runningAgent ? "Running..." : "Run AI Agent"}
                </button>
                <span className="text-xs px-2.5 py-1 rounded-full border border-slate-700 bg-slate-900 font-mono text-sky-300">
                  {detail.case.status}
                </span>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-4">
              {detail.messages.map((m) => (
                <div
                  key={m.id}
                  className={`flex flex-col ${
                    m.sender_type === "user" ? "items-end" : "items-start"
                  }`}
                >
                  <div className="text-[11px] text-slate-500 mb-1 px-1 flex items-center gap-2">
                    <span>
                      {m.sender_name} ({m.sender_role}) ·{" "}
                      {new Date(m.created_at).toLocaleTimeString()}
                    </span>
                    {m.sender_type === "agent" && m.metadata?.is_replay_mode !== undefined && (
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] font-mono ${
                          m.metadata.is_replay_mode
                            ? "bg-amber-500/15 text-amber-300"
                            : "bg-emerald-500/15 text-emerald-300"
                        }`}
                      >
                        {m.metadata.is_replay_mode ? "Replay Mode" : m.metadata.provider}
                      </span>
                    )}
                  </div>
                  <div
                    className={`max-w-2xl rounded-xl px-4 py-2.5 text-sm whitespace-pre-wrap ${
                      m.sender_type === "user"
                        ? "bg-emerald-600/20 border border-emerald-500/30 text-slate-100"
                        : "bg-slate-900 border border-slate-800 text-slate-200"
                    }`}
                  >
                    {m.content}
                    {m.metadata?.tools_used && m.metadata.tools_used.length > 0 && (
                      <div className="mt-2 pt-2 border-t border-slate-800 flex flex-wrap gap-1">
                        {m.metadata.tools_used.map((t, idx) => (
                          <span
                            key={idx}
                            className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-950 border border-slate-700 text-sky-300"
                          >
                            tool:{t}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>

            <form
              onSubmit={(e) => void handleSendMessage(e)}
              className="p-4 border-t border-slate-800 bg-slate-900/40 space-y-2"
            >
              <div className="flex gap-2">
                <input
                  type="text"
                  value={messageInput}
                  onChange={(e) => setMessageInput(e.target.value)}
                  placeholder="Provide clarification or follow-up details..."
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
                />
                <button
                  type="submit"
                  disabled={sending || !messageInput.trim()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 px-4 py-2 text-sm font-medium text-white"
                >
                  <Send className="w-4 h-4" />
                  {sending ? "Thinking..." : "Send"}
                </button>
              </div>
            </form>
          </>
        )}
      </div>

      {/* Right Context, Investigation/PR, Traces & Audit Dossier */}
      {detail && (
        <div className="w-[28rem] border-l border-slate-800 bg-slate-900/40 flex flex-col">
          <div className="flex border-b border-slate-800 text-[11px] font-medium">
            <button
              type="button"
              onClick={() => setRightTab("context")}
              className={`flex-1 py-2.5 flex items-center justify-center gap-1 border-b-2 ${
                rightTab === "context"
                  ? "border-emerald-400 text-emerald-300"
                  : "border-transparent text-slate-400 hover:text-slate-200"
              }`}
            >
              <FileCode2 className="w-3.5 h-3.5" />
              Context
            </button>
            <button
              type="button"
              onClick={() => setRightTab("prd")}
              className={`flex-1 py-2.5 flex items-center justify-center gap-1 border-b-2 ${
                rightTab === "prd"
                  ? "border-emerald-400 text-emerald-300"
                  : "border-transparent text-slate-400 hover:text-slate-200"
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              PRD
            </button>
            <button
              type="button"
              onClick={() => setRightTab("investigation")}
              className={`flex-1 py-2.5 flex items-center justify-center gap-1 border-b-2 ${
                rightTab === "investigation"
                  ? "border-emerald-400 text-emerald-300"
                  : "border-transparent text-slate-400 hover:text-slate-200"
              }`}
            >
              <GitBranch className="w-3.5 h-3.5" />
              Fix &amp; PR ({detail.pr_proposals.length + escalationTickets.length})
            </button>
            <button
              type="button"
              onClick={() => setRightTab("traces")}
              className={`flex-1 py-2.5 flex items-center justify-center gap-1 border-b-2 ${
                rightTab === "traces"
                  ? "border-emerald-400 text-emerald-300"
                  : "border-transparent text-slate-400 hover:text-slate-200"
              }`}
            >
              <Wrench className="w-3.5 h-3.5" />
              Evidence ({detail.agent_runs?.length ?? 0})
            </button>
            <button
              type="button"
              onClick={() => setRightTab("timeline")}
              className={`flex-1 py-2.5 flex items-center justify-center gap-1 border-b-2 ${
                rightTab === "timeline"
                  ? "border-emerald-400 text-emerald-300"
                  : "border-transparent text-slate-400 hover:text-slate-200"
              }`}
            >
              <Clock className="w-3.5 h-3.5" />
              Audit
            </button>
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-4 text-xs">
            {rightTab === "context" && (
              <>
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-2">
                  <div className="flex justify-between">
                    <span className="text-slate-400">Category</span>
                    <span className="font-mono text-violet-300">
                      {detail.case.current_category ?? "unclassified"}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-400">Disposition</span>
                    <span className="font-mono text-amber-300">
                      {detail.case.current_disposition}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-400">Context Sufficiency</span>
                    <span className="font-mono text-emerald-300">
                      {Math.round(detail.working_memory.sufficiency_score * 100)}%
                    </span>
                  </div>
                  {canManageCase && (
                    <div className="pt-2 border-t border-slate-800">
                      <label className="block text-[11px] text-slate-400 mb-1">
                        Update Status ({currentUser.role})
                      </label>
                      <select
                        value={detail.case.status}
                        onChange={(e) => void handleStatusChange(e.target.value)}
                        className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200"
                      >
                        {[
                          "intake",
                          "investigating",
                          "pm_discovery",
                          "awaiting_human",
                          "in_delivery",
                          "awaiting_validation",
                          "resolved",
                          "reopened",
                          "escalated",
                          "closed",
                        ].map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                </div>

                {/* Hypotheses vs Confirmed Findings */}
                <div className="space-y-1.5">
                  <div className="font-medium text-slate-300">Hypotheses &amp; Findings</div>
                  {detail.working_memory.hypotheses.length === 0 ? (
                    <p className="text-slate-500">No root-cause hypotheses recorded yet.</p>
                  ) : (
                    detail.working_memory.hypotheses.map((h, idx) => (
                      <div
                        key={idx}
                        className="rounded border border-slate-800 bg-slate-950/60 p-2.5 space-y-1"
                      >
                        <div className="flex justify-between items-center">
                          <span className="text-slate-200 font-medium">{h.hypothesis}</span>
                          <span
                            className={`text-[10px] font-mono px-1.5 py-0.5 rounded ${
                              h.status === "confirmed"
                                ? "bg-emerald-500/15 text-emerald-300"
                                : h.status === "refuted"
                                ? "bg-rose-500/15 text-rose-300"
                                : "bg-amber-500/15 text-amber-300"
                            }`}
                          >
                            {h.status}
                          </span>
                        </div>
                        {h.evidence && <div className="text-slate-400">{h.evidence}</div>}
                      </div>
                    ))
                  )}
                </div>

                <div className="space-y-1.5">
                  <div className="font-medium text-slate-300">Classification History</div>
                  {detail.classification_history.map((ch) => (
                    <div
                      key={ch.id}
                      className="rounded border border-slate-800 bg-slate-950/60 p-2.5 space-y-1"
                    >
                      <div className="flex justify-between">
                        <span className="font-mono text-violet-300">
                          v{ch.version}: {ch.previous_category ? `${ch.previous_category} → ` : ""}
                          {ch.new_category}
                        </span>
                        <span className="font-mono text-emerald-300">
                          {Math.round(ch.confidence * 100)}%
                        </span>
                      </div>
                      <div className="text-slate-300">{ch.reasoning}</div>
                    </div>
                  ))}
                </div>

                <div className="space-y-1.5">
                  <div className="font-medium text-slate-300">Known Facts (Confirmed)</div>
                  {detail.working_memory.known_facts.map((f, idx) => (
                    <div
                      key={idx}
                      className="rounded border border-slate-800 bg-slate-950/50 p-2 text-slate-300"
                    >
                      <div>{f.fact}</div>
                      <div className="text-[10px] text-slate-500 mt-0.5">Source: {f.source}</div>
                    </div>
                  ))}
                </div>

                <div className="space-y-1.5">
                  <div className="font-medium text-slate-300">Follow-up Questions</div>
                  {detail.working_memory.open_questions.length === 0 ? (
                    <p className="text-slate-500">None pending.</p>
                  ) : (
                    detail.working_memory.open_questions.map((q) => (
                      <div
                        key={q.id}
                        className={`rounded border p-2 ${
                          q.answered
                            ? "border-emerald-500/20 bg-emerald-500/5 text-slate-500 line-through"
                            : "border-amber-500/30 bg-amber-500/10 text-amber-200"
                        }`}
                      >
                        {q.question}
                      </div>
                    ))
                  )}
                </div>

                {/* Post-Delivery Validation */}
                {detail.case.status === "resolved" && (
                  <div className="rounded-lg border border-sky-500/30 bg-sky-500/5 p-3 space-y-2">
                    <div className="font-medium text-sky-300">Post-Delivery Validation</div>
                    <input
                      type="text"
                      value={valNote}
                      onChange={(e) => setValNote(e.target.value)}
                      placeholder="Confirm fix works or explain why issue persists..."
                      className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
                    />
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => void handleValidateDelivery(true)}
                        className="flex-1 rounded bg-emerald-600 py-1 text-xs text-white"
                      >
                        Confirm &amp; Close
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleValidateDelivery(false)}
                        className="flex-1 rounded border border-rose-500/40 bg-rose-500/10 py-1 text-xs text-rose-300"
                      >
                        Reopen Issue
                      </button>
                    </div>
                  </div>
                )}

                {/* AI Feedback */}
                <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 space-y-2">
                  <div className="font-medium text-slate-300">AI Decision Feedback</div>
                  <input
                    type="text"
                    value={fbNote}
                    onChange={(e) => setFbNote(e.target.value)}
                    placeholder="Record correction or praise for Knowledge Base..."
                    className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs"
                  />
                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => void handleSubmitFeedback(true)}
                      className="flex-1 rounded border border-emerald-500/40 bg-emerald-500/10 py-1 text-[11px] text-emerald-300"
                    >
                      Mark Correct
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleSubmitFeedback(false)}
                      className="flex-1 rounded border border-rose-500/40 bg-rose-500/10 py-1 text-[11px] text-rose-300"
                    >
                      Flag Incorrect
                    </button>
                  </div>
                </div>
              </>
            )}

            {rightTab === "prd" && (
              <PrdConflictPanel
                caseId={detail.case.id}
                currentUser={currentUser}
                onUpdated={() => {
                  void loadCaseDetail(detail.case.id);
                  void refreshCases(false);
                }}
              />
            )}

            {rightTab === "investigation" && (
              <div className="space-y-4">
                {detail.pr_proposals.length === 0 && escalationTickets.length === 0 && (
                  <p className="text-slate-500">
                    No sandbox code patches or escalation dossiers yet for this case.
                  </p>
                )}

                {detail.pr_proposals.map((pr) => (
                  <div
                    key={pr.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 space-y-2.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-semibold text-slate-100">{pr.title}</div>
                        <div className="font-mono text-[11px] text-sky-300 mt-0.5">
                          Branch: {pr.branch_name} · Attempt #{pr.attempt_number}
                        </div>
                      </div>
                      <span
                        className={`text-[10px] font-mono px-2 py-0.5 rounded-full border ${
                          pr.status === "merged"
                            ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                            : pr.status === "pending_review"
                            ? "border-amber-500/40 bg-amber-500/15 text-amber-300"
                            : "border-rose-500/40 bg-rose-500/15 text-rose-300"
                        }`}
                      >
                        {pr.status}
                      </span>
                    </div>

                    <div className="text-slate-300">
                      <span className="font-medium text-slate-400">Plain-English Summary: </span>
                      {pr.root_cause_summary}
                    </div>

                    {pr.files_changed && pr.files_changed.length > 0 && (
                      <div className="flex flex-wrap gap-1">
                        {pr.files_changed.map((f) => (
                          <span
                            key={f}
                            className="font-mono text-[10px] px-1.5 py-0.5 rounded bg-slate-900 border border-slate-700 text-slate-300"
                          >
                            {f}
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="flex items-center gap-1.5 text-[11px]">
                      {pr.test_passed ? (
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                      ) : (
                        <XCircle className="w-3.5 h-3.5 text-rose-400" />
                      )}
                      <span className={pr.test_passed ? "text-emerald-300" : "text-rose-300"}>
                        {pr.test_passed ? "Automated Tests Passed" : "Automated Tests Failed"} (
                        {pr.test_command})
                      </span>
                    </div>

                    {pr.diff_patch && (
                      <pre className="rounded border border-slate-800 bg-slate-900 p-2 font-mono text-[10px] text-slate-200 overflow-x-auto max-h-44">
                        {pr.diff_patch}
                      </pre>
                    )}

                    {pr.test_output && (
                      <pre className="rounded border border-slate-800 bg-slate-900 p-2 font-mono text-[10px] text-slate-400 overflow-x-auto max-h-32">
                        {pr.test_output}
                      </pre>
                    )}

                    {pr.status === "pending_review" && (
                      <div className="pt-2 border-t border-slate-800">
                        {canApprovePr ? (
                          <div className="flex gap-2">
                            <button
                              type="button"
                              disabled={prBusy === pr.id}
                              onClick={() => void handleApprovePr(pr.id)}
                              className="flex-1 inline-flex items-center justify-center gap-1.5 rounded bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 py-1.5 text-xs font-medium text-white"
                            >
                              <GitMerge className="w-3.5 h-3.5" />
                              Approve &amp; Merge to Sandbox Main
                            </button>
                            <button
                              type="button"
                              disabled={prBusy === pr.id}
                              onClick={() => void handleRejectPr(pr.id)}
                              className="rounded border border-rose-500/40 bg-rose-500/10 hover:bg-rose-500/20 px-3 py-1.5 text-xs text-rose-300"
                            >
                              Reject
                            </button>
                          </div>
                        ) : (
                          <div className="text-[11px] text-amber-300">
                            Pending human Engineer/Admin approval (your role: {currentUser.role}).
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}

                {escalationTickets.map((t) => (
                  <div
                    key={t.id}
                    className="rounded-lg border border-rose-500/40 bg-rose-500/5 p-3 space-y-2.5"
                  >
                    <div className="flex items-center gap-2 text-rose-300 font-semibold">
                      <AlertTriangle className="w-4 h-4" />
                      <span>
                        Escalation Dossier · {t.ticket_key} ({t.status})
                      </span>
                    </div>
                    {t.escalation_dossier && (
                      <>
                        <div className="text-slate-200">
                          <span className="text-slate-400 font-medium">Why Autonomous Fix Stopped: </span>
                          {t.escalation_dossier.unresolved_reason}
                        </div>
                        <div>
                          <div className="font-medium text-slate-300 mb-1">
                            Patch Attempts ({t.escalation_dossier.patch_attempts.length}):
                          </div>
                          {t.escalation_dossier.patch_attempts.map((att) => (
                            <div
                              key={att.attempt_number}
                              className="rounded border border-slate-800 bg-slate-950 p-2 mb-1.5 space-y-1"
                            >
                              <div className="font-mono text-[11px] text-rose-300">
                                Attempt #{att.attempt_number} ({att.branch_name}) — FAILED
                              </div>
                              <pre className="font-mono text-[10px] text-slate-400 overflow-x-auto max-h-28">
                                {att.test_output}
                              </pre>
                            </div>
                          ))}
                        </div>
                        <div>
                          <div className="font-medium text-slate-300 mb-1">Recommended Next Steps:</div>
                          <ul className="list-disc pl-4 space-y-0.5 text-slate-300">
                            {t.escalation_dossier.recommended_next_steps.map((s, i) => (
                              <li key={i}>{s}</li>
                            ))}
                          </ul>
                        </div>
                      </>
                    )}
                  </div>
                ))}
              </div>
            )}

            {rightTab === "traces" && (
              <div className="space-y-3">
                {(!detail.agent_runs || detail.agent_runs.length === 0) ? (
                  <p className="text-slate-500">No agent runs recorded for this case yet.</p>
                ) : (
                  detail.agent_runs.map((run) => (
                    <div
                      key={run.id}
                      className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-2"
                    >
                      <div className="flex justify-between items-center">
                        <span className="font-mono text-emerald-300 flex items-center gap-1">
                          <Bot className="w-3.5 h-3.5" />
                          {run.mode_start} → {run.mode_end ?? run.mode_start}
                        </span>
                        <span className="font-mono text-[11px] text-sky-300">{run.status}</span>
                      </div>
                      <div className="text-[11px] text-slate-400 font-mono">
                        {run.total_tokens} tok · {run.total_latency_ms}ms · $
                        {run.total_cost_usd.toFixed(5)}
                      </div>
                      <div className="space-y-1.5 pt-1 border-t border-slate-800">
                        {run.steps.map((s) => (
                          <details
                            key={s.id}
                            className="rounded bg-slate-900/90 border border-slate-800/80 p-2 text-[11px]"
                          >
                            <summary className="flex justify-between font-mono cursor-pointer">
                              <span className="text-sky-300">
                                #{s.step_index} {s.tool_name ? `tool:${s.tool_name}` : s.step_type}
                              </span>
                              <span className="text-slate-500">
                                {s.status} · {s.latency_ms}ms
                              </span>
                            </summary>
                            <pre className="mt-1.5 text-[10px] text-slate-400 overflow-x-auto max-h-36">
                              {JSON.stringify({ input: s.input, output: s.output }, null, 2)}
                            </pre>
                          </details>
                        ))}
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {rightTab === "timeline" && (
              <div className="space-y-2">
                {detail.audit_timeline.map((ev) => (
                  <div
                    key={ev.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 space-y-1"
                  >
                    <div className="flex justify-between">
                      <span className="font-mono text-sky-300">{ev.action}</span>
                      <span className="text-[10px] text-slate-500">
                        {new Date(ev.created_at).toLocaleTimeString()}
                      </span>
                    </div>
                    <div className="text-slate-400">Actor: {ev.actor_name}</div>
                    {ev.reason && <div className="text-slate-500">{ev.reason}</div>}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* New Case Modal */}
      {showNewModal && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center p-4 z-50">
          <div className="max-w-lg w-full rounded-xl border border-slate-800 bg-slate-900 p-5 space-y-4">
            <h3 className="text-base font-semibold text-slate-100">Submit New Request</h3>
            <form onSubmit={(e) => void handleCreateCase(e)} className="space-y-3">
              <div>
                <label className="block text-xs text-slate-400 mb-1">Title (optional)</label>
                <input
                  type="text"
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Auto-derived from description if left blank"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                />
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">
                  Describe the problem or requirement
                </label>
                <textarea
                  required
                  rows={4}
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="e.g., The collection dashboard is showing incorrect numbers."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                />
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {SUGGESTED_PROMPTS.map((p) => (
                    <button
                      key={p}
                      type="button"
                      onClick={() => setNewDesc(p)}
                      className="text-[11px] px-2 py-1 rounded border border-slate-700 bg-slate-950 hover:border-emerald-500/50 text-slate-300 text-left"
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label className="block text-xs text-slate-400 mb-1">Priority</label>
                <select
                  value={newPriority}
                  onChange={(e) => setNewPriority(e.target.value)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200"
                >
                  <option value="low">low</option>
                  <option value="medium">medium</option>
                  <option value="high">high</option>
                  <option value="critical">critical</option>
                </select>
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowNewModal(false)}
                  className="px-3 py-1.5 rounded-lg border border-slate-700 text-xs text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-xs font-medium text-white"
                >
                  {creating ? "Running AI..." : "Create & Run AI"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
