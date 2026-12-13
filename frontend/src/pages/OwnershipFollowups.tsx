import { useEffect, useState } from "react";
import { Bell, Check, Clock, Play, Users } from "lucide-react";
import { api } from "../api";
import type { User } from "../types";

interface OwnershipFollowupsProps {
  currentUser: User;
  onSelectCase: (caseId: string) => void;
}

export default function OwnershipFollowups({
  currentUser,
  onSelectCase,
}: OwnershipFollowupsProps) {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.ownershipOverview>> | null>(null);
  const [demoUsers, setDemoUsers] = useState<User[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    setError(null);
    try {
      const [ov, users] = await Promise.all([api.ownershipOverview(), api.demoUsers()]);
      setData(ov);
      setDemoUsers(users);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load ownership overview");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleRunScheduler() {
    setRunning(true);
    try {
      await api.runSchedulerNow();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scheduler failed");
    } finally {
      setRunning(false);
    }
  }

  const canManage = currentUser.role !== "requester";

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <Users className="w-5 h-5 text-sky-400" />
          <div>
            <h2 className="text-lg font-semibold text-slate-100">
              Ownership, Follow-ups &amp; Internal Notifications
            </h2>
            <p className="text-xs text-slate-400">
              15-second background scheduler polling `followup_jobs`. Reminders are simulated internally (in-app DB records, not external Slack/email).
            </p>
          </div>
        </div>
        {canManage && (
          <button
            type="button"
            disabled={running}
            onClick={() => void handleRunScheduler()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 px-3 py-1.5 text-xs font-medium text-white"
          >
            <Play className="w-3.5 h-3.5" />
            {running ? "Running..." : "Run Due Follow-ups Now"}
          </button>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {!data ? (
        <div className="text-xs text-slate-400">Loading ownership &amp; scheduler state...</div>
      ) : (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Case Ownership */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h3 className="text-sm font-medium text-slate-200">
                Case Ownership &amp; Overdue Tracking ({data.cases.length})
              </h3>
              <div className="space-y-2 max-h-72 overflow-y-auto text-xs">
                {data.cases.map((c) => (
                  <div
                    key={c.id}
                    className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0">
                      <button
                        type="button"
                        onClick={() => onSelectCase(c.id)}
                        className="font-mono text-emerald-400 hover:underline mr-2"
                      >
                        {c.case_key}
                      </button>
                      <span className="text-slate-200">{c.title}</span>
                      <div className="text-[11px] text-slate-400 mt-0.5">
                        Status: {c.status} {c.is_overdue && "· OVERDUE"}
                      </div>
                    </div>
                    {canManage ? (
                      <select
                        value={c.assigned_owner_id || ""}
                        onChange={(e) => {
                          if (e.target.value) {
                            void api.assignCaseOwner(c.id, e.target.value).then(() => load());
                          }
                        }}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px]"
                      >
                        <option value="">Unassigned</option>
                        {demoUsers.map((u) => (
                          <option key={u.id} value={u.id}>
                            {u.name} ({u.role})
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="text-slate-400">{c.assigned_owner_name ?? "Autonomous"}</span>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {/* Notifications */}
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h3 className="text-sm font-medium text-slate-200 flex items-center gap-1.5">
                <Bell className="w-4 h-4 text-amber-400" />
                My Internal Notifications ({data.notifications.length})
              </h3>
              {data.notifications.length === 0 ? (
                <p className="text-xs text-slate-500">No notifications yet.</p>
              ) : (
                <div className="space-y-2 max-h-72 overflow-y-auto text-xs">
                  {data.notifications.map((n) => (
                    <div
                      key={n.id}
                      className={`rounded-lg border p-2.5 flex justify-between gap-2 ${
                        n.is_read
                          ? "border-slate-800/60 bg-slate-950/30 text-slate-400"
                          : "border-amber-500/30 bg-amber-500/5 text-slate-200"
                      }`}
                    >
                      <div>
                        <div className="font-medium">{n.title}</div>
                        <div className="text-slate-400 mt-0.5">{n.body}</div>
                        <div className="text-[10px] font-mono text-slate-500 mt-1">{n.channel}</div>
                      </div>
                      {!n.is_read && (
                        <button
                          type="button"
                          onClick={() => void api.markNotificationRead(n.id).then(() => load())}
                          className="self-start rounded border border-slate-700 p-1 text-emerald-300"
                          title="Mark read"
                        >
                          <Check className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Follow-up Jobs */}
          <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
            <h3 className="text-sm font-medium text-slate-200 flex items-center gap-1.5">
              <Clock className="w-4 h-4 text-sky-400" />
              Scheduled Follow-up Jobs (Polling: {data.scheduler_interval_seconds}s)
            </h3>
            {data.followup_jobs.length === 0 ? (
              <p className="text-xs text-slate-500">No follow-up jobs scheduled.</p>
            ) : (
              <div className="space-y-1.5 text-xs">
                {data.followup_jobs.map((j) => (
                  <div
                    key={j.id}
                    className="rounded border border-slate-800 bg-slate-950/50 px-3 py-2 flex justify-between"
                  >
                    <span className="font-mono text-sky-300">
                      {j.job_type} ({j.status})
                    </span>
                    <span className="text-slate-400">{j.result_note ?? j.scheduled_for}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
