import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, ClipboardCheck, FlaskConical, Play, RotateCcw, XCircle } from "lucide-react";
import { api } from "../api";

interface DemoLabProps {
  onSelectCase: (caseId: string) => void;
}

type EvalRunData = NonNullable<Awaited<ReturnType<typeof api.getEvaluationResults>>["latest_run"]>;

export default function DemoLab({ onSelectCase }: DemoLabProps) {
  const [scenarios, setScenarios] = useState<Awaited<ReturnType<typeof api.listDemoScenarios>>["scenarios"]>([]);
  const [results, setResults] = useState<Record<string, Awaited<ReturnType<typeof api.runDemoScenario>>>>({});
  const [evalRun, setEvalRun] = useState<EvalRunData | null>(null);
  const [runningEval, setRunningEval] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const [res, evRes] = await Promise.all([api.listDemoScenarios(), api.getEvaluationResults()]);
      setScenarios(res.scenarios);
      setEvalRun(evRes.latest_run);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Demo Lab");
    }
  }

  async function handleRunEval() {
    setRunningEval(true);
    setError(null);
    try {
      const res = await api.runEvaluations();
      setEvalRun(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Evaluation suite run failed");
    } finally {
      setRunningEval(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleRun(id: string) {
    setBusyId(id);
    setError(null);
    try {
      const res = await api.runDemoScenario(id);
      setResults((prev) => ({ ...prev, [id]: res }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scenario run failed");
    } finally {
      setBusyId(null);
    }
  }

  async function handleReset(id: string) {
    setBusyId(id);
    try {
      await api.resetDemoScenario(id);
      setResults((prev) => {
        const copy = { ...prev };
        delete copy[id];
        return copy;
      });
      await load();
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center gap-2.5">
        <FlaskConical className="w-5 h-5 text-emerald-400" />
        <div>
          <h2 className="text-lg font-semibold text-slate-100">
            Demo Lab — Five Mandatory Scenarios
          </h2>
          <p className="text-xs text-slate-400">
            Every scenario executes live through the real ReAct orchestrator, ToolRegistry, SQLite DB, and CollectOps sandbox (never hardcoded outcomes).
          </p>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {scenarios.map((s) => {
          const runOut = results[s.id];
          const isBusy = busyId === s.id;
          return (
            <div
              key={s.id}
              className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3 flex flex-col justify-between"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <h3 className="text-sm font-semibold text-slate-100">{s.title}</h3>
                  {s.latest_case && (
                    <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-950 border border-slate-700 text-sky-300">
                      {s.latest_case.case_key}: {s.latest_case.status}
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-300">{s.description}</p>
                <p className="text-[11px] text-slate-400">
                  <span className="text-slate-500 font-medium">Expected: </span>
                  {s.expected_behavior}
                </p>

                {runOut && (
                  <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 space-y-2 text-xs">
                    <div className="flex justify-between font-mono">
                      <span className="text-emerald-300">
                        {runOut.case.case_key} · {runOut.case.category} ({runOut.case.disposition})
                      </span>
                      <span className="text-amber-300">{runOut.case.status}</span>
                    </div>
                    <div className="text-[11px] text-slate-400">
                      PRs: {runOut.artifacts.pr_proposals_count} | PRDs: {runOut.artifacts.prds_count} | Conflicts:{" "}
                      {runOut.artifacts.conflicts_count} | Tickets: {runOut.artifacts.tickets_count}
                    </div>
                    <div className="text-[11px] text-slate-400">
                      Traces:{" "}
                      {runOut.runs.map((r) => `${r.mode_start}→${r.mode_end} (${r.steps.length} steps)`).join(" ; ")}
                    </div>
                    <button
                      type="button"
                      onClick={() => onSelectCase(runOut.case.id)}
                      className="inline-flex items-center gap-1 text-emerald-400 hover:underline font-medium"
                    >
                      Open Case Dossier &amp; Diffs
                      <ArrowRight className="w-3 h-3" />
                    </button>
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2 pt-2 border-t border-slate-800">
                <button
                  type="button"
                  disabled={busyId !== null}
                  onClick={() => void handleRun(s.id)}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 py-1.5 text-xs font-medium text-white"
                >
                  <Play className="w-3.5 h-3.5" />
                  {isBusy ? "Executing Orchestrator..." : "Run Demonstration"}
                </button>
                <button
                  type="button"
                  disabled={busyId !== null}
                  onClick={() => void handleReset(s.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-300"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  Reset
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {/* 20-Case Evaluation Framework Results */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ClipboardCheck className="w-5 h-5 text-sky-400" />
            <div>
              <h3 className="text-sm font-semibold text-slate-100">
                20-Case Evaluation Suite
              </h3>
              <p className="text-xs text-slate-400">
                Executes real ResolveAI workflows (classification, RCA, patching, PRD, conflicts, RBAC, sandbox security, auditability) and persists results to SQLite.
              </p>
            </div>
          </div>
          <button
            type="button"
            disabled={runningEval || busyId !== null}
            onClick={() => void handleRunEval()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 px-3 py-1.5 text-xs font-medium text-white"
          >
            <Play className="w-3.5 h-3.5" />
            {runningEval ? "Running 20 Cases..." : "Run 20-Case Evaluation"}
          </button>
        </div>

        {evalRun ? (
          <div className="space-y-3">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-slate-400">Evaluated Cases</div>
                <div className="text-lg font-semibold text-slate-100">{evalRun.total_cases}</div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-slate-400">Passed / Failed</div>
                <div className="text-lg font-semibold text-emerald-400">
                  {evalRun.passed_cases} <span className="text-slate-500">/</span>{" "}
                  <span className={evalRun.failed_cases > 0 ? "text-rose-400" : "text-slate-400"}>
                    {evalRun.failed_cases}
                  </span>
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-slate-400">Overall Pass Rate</div>
                <div className="text-lg font-semibold text-sky-400">
                  {Math.round(((evalRun.passed_cases / Math.max(1, evalRun.total_cases)) * 100) * 10) / 10}%
                </div>
              </div>
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-slate-400">Execution Mode</div>
                <div className="text-sm font-medium text-amber-300 mt-1">
                  {String(evalRun.metrics_summary.execution_mode ?? "replay")}
                </div>
              </div>
            </div>

            <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-800 divide-y divide-slate-800 bg-slate-950/70">
              {evalRun.results.map((r) => (
                <div key={r.eval_id} className="p-2.5 flex items-start justify-between gap-3 text-xs">
                  <div className="space-y-0.5">
                    <div className="flex items-center gap-2 font-medium text-slate-200">
                      {r.passed ? (
                        <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                      ) : (
                        <XCircle className="w-3.5 h-3.5 text-rose-400 shrink-0" />
                      )}
                      <span>{r.eval_id}: {r.scenario_name}</span>
                    </div>
                    <div className="text-slate-400 pl-5">Actual: {r.actual_behavior}</div>
                    <div className="text-slate-500 pl-5">Evidence: {r.evidence}</div>
                  </div>
                  <span className="text-[11px] text-slate-500 shrink-0">{r.latency_ms}ms</span>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-slate-800 p-4 text-xs text-slate-400">
            No evaluation run recorded yet. Click "Run 20-Case Evaluation" to execute and persist the suite.
          </div>
        )}
      </div>
    </div>
  );
}
