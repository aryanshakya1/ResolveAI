import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { api } from "../api";
import type { CaseSummary } from "../types";

interface RequestsListProps {
  onSelectCase: (id: string) => void;
}

export default function RequestsList({ onSelectCase }: RequestsListProps) {
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function load(query = search) {
    setLoading(true);
    setError(null);
    try {
      const res = await api.listCases({ search: query || undefined });
      setCases(res.cases);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load requests");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load("");
  }, []);

  return (
    <div className="p-6 space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-100">All Accessible Requests</h2>
          <p className="text-xs text-slate-400">
            Visibility obeys RBAC (requesters see own/participating cases; PM/Eng/Admin see all).
          </p>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void load(search);
          }}
          className="flex items-center gap-2"
        >
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-2.5 top-2.5" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search key or title..."
              className="rounded-lg border border-slate-700 bg-slate-900 pl-8 pr-3 py-1.5 text-xs text-slate-100"
            />
          </div>
          <button
            type="submit"
            className="rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-3 py-1.5 text-xs text-slate-200"
          >
            Filter
          </button>
        </form>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {error}
        </div>
      )}

      {loading ? (
        <div className="text-xs text-slate-400">Loading requests...</div>
      ) : cases.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900/50 p-6 text-center text-xs text-slate-500">
          No matching requests found.
        </div>
      ) : (
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900 border-b border-slate-800 text-slate-400">
              <tr>
                <th className="px-4 py-2.5">Key</th>
                <th className="px-4 py-2.5">Title</th>
                <th className="px-4 py-2.5">Category</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Priority</th>
                <th className="px-4 py-2.5">Requester</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {cases.map((c) => (
                <tr
                  key={c.id}
                  onClick={() => onSelectCase(c.id)}
                  className="hover:bg-slate-800/40 cursor-pointer"
                >
                  <td className="px-4 py-2.5 font-mono text-emerald-400">{c.case_key}</td>
                  <td className="px-4 py-2.5 text-slate-200">{c.title}</td>
                  <td className="px-4 py-2.5 font-mono text-violet-300">
                    {c.current_category ?? "unclassified"}
                  </td>
                  <td className="px-4 py-2.5 font-mono text-sky-300">{c.status}</td>
                  <td className="px-4 py-2.5">{c.priority}</td>
                  <td className="px-4 py-2.5 text-slate-400">{c.created_by_name}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
