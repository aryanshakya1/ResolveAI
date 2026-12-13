import { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  FileText,
  FolderGit2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import { api } from "../api";
import type { DashboardOverview } from "../types";

interface OverviewDashboardProps {
  onSelectCase: (caseId: string) => void;
  onGoToWorkspace: () => void;
}

export default function OverviewDashboard({
  onSelectCase,
  onGoToWorkspace,
}: OverviewDashboardProps) {
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const res = await api.dashboardOverview();
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load overview");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  if (loading) {
    return (
      <div className="p-6 text-sm text-slate-400">
        Loading real-time platform metrics from SQLite...
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="p-6">
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-300 flex items-center justify-between">
          <span>{error ?? "Unable to load dashboard."}</span>
          <button
            type="button"
            onClick={() => void load()}
            className="px-3 py-1 rounded bg-rose-500/20 hover:bg-rose-500/30 text-xs font-medium"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  const { kpis } = data;
  const statCards = [
    { label: "Total Requests", value: kpis.total_requests, icon: FolderGit2, color: "text-sky-400" },
    { label: "Open Bugs", value: kpis.open_bugs, icon: AlertTriangle, color: "text-amber-400" },
    { label: "Active PRDs", value: kpis.active_prds, icon: FileText, color: "text-violet-400" },
    { label: "Resolved Autonomously", value: kpis.resolved_autonomously, icon: CheckCircle2, color: "text-emerald-400" },
    { label: "Pending Approvals", value: kpis.pending_approvals, icon: ShieldAlert, color: "text-orange-400" },
    { label: "Escalated Issues", value: kpis.escalated_issues, icon: Activity, color: "text-rose-400" },
    {
      label: "Avg Resolution Time",
      value: kpis.avg_resolution_hours !== null ? `${kpis.avg_resolution_hours}h` : "—",
      icon: Clock,
      color: "text-cyan-400",
    },
    {
      label: "AI Success Rate",
      value: kpis.ai_success_rate !== null ? `${kpis.ai_success_rate}%` : "—",
      icon: Bot,
      color: "text-emerald-400",
    },
  ];

  const totalForBars = Math.max(1, kpis.total_requests);

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold text-slate-100">Operations Overview</h2>
          <p className="text-xs text-slate-400">
            Live database-calculated metrics across cases, PRDs, approvals, and agent runs.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
          <button
            type="button"
            onClick={onGoToWorkspace}
            className="rounded-lg bg-emerald-600 hover:bg-emerald-500 px-3 py-1.5 text-xs font-medium text-white"
          >
            Open AI Workspace
          </button>
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {statCards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs text-slate-400">{card.label}</span>
                <Icon className={`w-4 h-4 ${card.color}`} />
              </div>
              <div className="text-2xl font-semibold text-slate-100">{card.value}</div>
            </div>
          );
        })}
      </div>

      {/* Distributions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-sm font-medium text-slate-200">Request Status Distribution</h3>
          {data.status_distribution.length === 0 ? (
            <p className="text-xs text-slate-500 py-4">
              No requests recorded yet. Create a request in AI Workspace to populate distributions.
            </p>
          ) : (
            <div className="space-y-2">
              {data.status_distribution.map((row) => (
                <div key={row.status} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-300 font-mono">{row.status}</span>
                    <span className="text-slate-400">{row.count}</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className="h-full bg-sky-500 rounded-full"
                      style={{ width: `${Math.round((row.count / totalForBars) * 100)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-sm font-medium text-slate-200">Request Category Distribution</h3>
          {data.category_distribution.length === 0 ? (
            <p className="text-xs text-slate-500 py-4">No categorized requests yet.</p>
          ) : (
            <div className="space-y-2">
              {data.category_distribution.map((row) => (
                <div key={row.category} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="text-slate-300 font-mono">{row.category}</span>
                    <span className="text-slate-400">{row.count}</span>
                  </div>
                  <div className="h-1.5 rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className="h-full bg-violet-500 rounded-full"
                      style={{ width: `${Math.round((row.count / totalForBars) * 100)}%` }}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Lists */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-sm font-medium text-slate-200">Pending Actions &amp; Approvals</h3>
          {data.pending_actions.length === 0 ? (
            <p className="text-xs text-slate-500 py-3">No pending approvals in queue.</p>
          ) : (
            <div className="space-y-2">
              {data.pending_actions.map((ap) => (
                <button
                  key={ap.id}
                  type="button"
                  onClick={() => onSelectCase(ap.case_id)}
                  className="w-full text-left rounded-lg border border-slate-800 bg-slate-950/60 hover:border-slate-700 p-3 text-xs space-y-1"
                >
                  <div className="flex justify-between">
                    <span className="font-mono text-amber-300">{ap.gate_type}</span>
                    <span className="text-slate-500">Requires {ap.required_role}</span>
                  </div>
                  <p className="text-slate-300">{ap.summary}</p>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-sm font-medium text-slate-200">Recently Resolved Issues</h3>
          {data.recently_resolved.length === 0 ? (
            <p className="text-xs text-slate-500 py-3">No resolved issues yet.</p>
          ) : (
            <div className="space-y-2">
              {data.recently_resolved.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onSelectCase(c.id)}
                  className="w-full text-left rounded-lg border border-slate-800 bg-slate-950/60 hover:border-slate-700 p-3 text-xs flex justify-between items-center"
                >
                  <div>
                    <span className="font-mono text-emerald-400 mr-2">{c.case_key}</span>
                    <span className="text-slate-200">{c.title}</span>
                  </div>
                  <span className="text-slate-500">{c.status}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Activity & Executions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-sm font-medium text-slate-200">Recent Audit Activity</h3>
          {data.recent_activity.length === 0 ? (
            <p className="text-xs text-slate-500 py-3">No audit activity yet.</p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {data.recent_activity.map((ev) => (
                <div
                  key={ev.id}
                  className="rounded-lg border border-slate-800/80 bg-slate-950/50 px-3 py-2 text-xs flex justify-between gap-3"
                >
                  <div>
                    <span className="font-mono text-sky-300">{ev.action}</span>
                    <span className="text-slate-400"> · {ev.actor_name}</span>
                    {ev.reason && <div className="text-slate-500 mt-0.5">{ev.reason}</div>}
                  </div>
                  <span className="text-[11px] text-slate-500 whitespace-nowrap">
                    {new Date(ev.created_at).toLocaleTimeString()}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-sm font-medium text-slate-200">AI Agent Execution History</h3>
          {data.agent_executions.length === 0 ? (
            <p className="text-xs text-slate-500 py-3">
              No AI agent executions yet (AI orchestration activates in Hours 5–9).
            </p>
          ) : (
            <div className="space-y-2 max-h-64 overflow-y-auto">
              {data.agent_executions.map((run) => (
                <div
                  key={run.id}
                  className="rounded-lg border border-slate-800/80 bg-slate-950/50 px-3 py-2 text-xs flex justify-between"
                >
                  <div>
                    <span className="font-mono text-emerald-300">{run.mode_start}</span>
                    <span className="text-slate-400"> · {run.status}</span>
                  </div>
                  <div className="text-slate-400 font-mono">
                    {run.total_tokens} tok · ${run.total_cost_usd.toFixed(4)}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
