import { useEffect, useState } from "react";
import { RotateCcw, Server } from "lucide-react";
import { api } from "../api";

export default function SandboxMonitor() {
  const [summary, setSummary] = useState<{
    business_date_ist: string;
    query_date_used: string;
    total_collected_inr: number;
    by_region: { region: string; tx_count: number; total_inr: number }[];
  } | null>(null);
  const [dialer, setDialer] = useState<{
    total_attempts: number;
    connected_calls: number;
    blocked_compliance: number;
    avg_talk_sec: number;
    avg_acw_sec: number;
  } | null>(null);
  const [config, setConfig] = useState<{ key: string; value: string; description: string }[]>([]);
  const [logs, setLogs] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  const [resetting, setResetting] = useState(false);

  async function load() {
    setLoading(true);
    try {
      const [s, d, c, l] = await Promise.all([
        api.sandboxSummary(),
        api.sandboxDialerMetrics(),
        api.sandboxConfig(),
        api.sandboxLogs(),
      ]);
      setSummary(s);
      setDialer(d);
      setConfig(c.config);
      setLogs(l.logs);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleReset() {
    setResetting(true);
    try {
      await api.sandboxReset();
      await load();
    } finally {
      setResetting(false);
    }
  }

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <Server className="w-5 h-5 text-sky-400" />
          <div>
            <h2 className="text-lg font-semibold text-slate-100">CollectOps Sandbox Monitor</h2>
            <p className="text-xs text-slate-400">
              Live state of the isolated target application (`collectops.db` + JSON logs).
            </p>
          </div>
        </div>
        <button
          type="button"
          disabled={resetting}
          onClick={() => void handleReset()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200"
        >
          <RotateCcw className="w-3.5 h-3.5" />
          {resetting ? "Resetting..." : "Reset Sandbox"}
        </button>
      </div>

      {loading ? (
        <div className="text-xs text-slate-400">Loading CollectOps sandbox telemetry...</div>
      ) : (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <div className="flex justify-between items-center">
                <h3 className="text-sm font-medium text-slate-200">
                  CollectOps Dashboard API (`/sandbox-api/dashboard/summary`)
                </h3>
                <span className="font-mono text-xs text-amber-300">
                  Total: ₹{summary?.total_collected_inr.toLocaleString()}
                </span>
              </div>
              <div className="space-y-1.5 text-xs">
                {summary?.by_region.map((r) => (
                  <div
                    key={r.region}
                    className="flex justify-between rounded bg-slate-950/60 px-3 py-2 border border-slate-800"
                  >
                    <span className="font-mono text-slate-300">
                      {r.region} ({r.tx_count} tx)
                    </span>
                    <span className="font-mono text-emerald-300">
                      ₹{r.total_inr.toLocaleString()}
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-3">
              <h3 className="text-sm font-medium text-slate-200">Dialer &amp; ACW Metrics</h3>
              {dialer && (
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div className="rounded bg-slate-950/60 p-2.5 border border-slate-800">
                    <div className="text-slate-400">Avg Talk Time</div>
                    <div className="text-base font-mono text-slate-100">{dialer.avg_talk_sec}s</div>
                  </div>
                  <div className="rounded bg-slate-950/60 p-2.5 border border-slate-800">
                    <div className="text-slate-400">Avg After-Call Work</div>
                    <div className="text-base font-mono text-amber-300">{dialer.avg_acw_sec}s</div>
                  </div>
                  <div className="rounded bg-slate-950/60 p-2.5 border border-slate-800">
                    <div className="text-slate-400">Connected Calls</div>
                    <div className="text-base font-mono text-emerald-300">{dialer.connected_calls}</div>
                  </div>
                  <div className="rounded bg-slate-950/60 p-2.5 border border-slate-800">
                    <div className="text-slate-400">Blocked (7 PM Rule)</div>
                    <div className="text-base font-mono text-rose-300">{dialer.blocked_compliance}</div>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
              <h3 className="text-sm font-medium text-slate-200">Sandbox Configuration</h3>
              <div className="space-y-1.5 text-xs">
                {config.map((c) => (
                  <div
                    key={c.key}
                    className="rounded border border-slate-800 bg-slate-950/60 p-2.5"
                  >
                    <div className="flex justify-between font-mono">
                      <span className="text-sky-300">{c.key}</span>
                      <span className="text-emerald-300">{c.value}</span>
                    </div>
                    <div className="text-slate-500 mt-0.5">{c.description}</div>
                  </div>
                ))}
              </div>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-2">
              <h3 className="text-sm font-medium text-slate-200">Structured JSON Logs</h3>
              <div className="space-y-1.5 max-h-64 overflow-y-auto font-mono text-[11px]">
                {logs.map((entry, idx) => (
                  <pre
                    key={idx}
                    className="rounded border border-slate-800 bg-slate-950 p-2 text-slate-300 overflow-x-auto"
                  >
                    {JSON.stringify(entry)}
                  </pre>
                ))}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
