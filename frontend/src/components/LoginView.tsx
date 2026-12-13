import { useEffect, useState } from "react";
import { Lock, LogIn, ShieldCheck } from "lucide-react";
import { api } from "../api";
import type { User } from "../types";

interface LoginViewProps {
  onLogin: (token: string, user: User) => void;
}

const ROLE_COLORS: Record<string, string> = {
  requester: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  product_manager: "bg-violet-500/15 text-violet-300 border-violet-500/30",
  engineer: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
  admin: "bg-amber-500/15 text-amber-300 border-amber-500/30",
};

export default function LoginView({ onLogin }: LoginViewProps) {
  const [users, setUsers] = useState<User[]>([]);
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .demoUsers()
      .then(setUsers)
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  async function handleSignIn(targetEmail: string) {
    setError(null);
    setSubmitting(true);
    try {
      const res = await api.login(targetEmail);
      onLogin(res.access_token, res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <div className="max-w-lg w-full rounded-xl border border-slate-800 bg-slate-900/90 p-6 shadow-xl space-y-6">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-emerald-500/15 border border-emerald-500/30">
            <ShieldCheck className="w-6 h-6 text-emerald-400" />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight">ResolveAI</h1>
            <p className="text-xs text-slate-400">
              From business problems to verified engineering outcomes.
            </p>
          </div>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (email.trim()) void handleSignIn(email.trim());
          }}
          className="space-y-3"
        >
          <label className="block text-xs font-medium text-slate-300">
            Sign in with organization email (HMAC-SHA256 signed Bearer session)
          </label>
          <div className="flex gap-2">
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="priya.ops@collectops.local"
              className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 px-4 py-2 text-sm font-medium text-white transition-colors"
            >
              <LogIn className="w-4 h-4" />
              Sign In
            </button>
          </div>
        </form>

        {error && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
            {error}
          </div>
        )}

        <div className="border-t border-slate-800 pt-4 space-y-2.5">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-400">
            <Lock className="w-3.5 h-3.5" />
            <span>Seeded RBAC Accounts (Click to issue signed session token)</span>
          </div>
          {loading ? (
            <div className="text-xs text-slate-500 py-3">Loading organization accounts...</div>
          ) : (
            <div className="space-y-2">
              {users.map((u) => (
                <button
                  key={u.id}
                  type="button"
                  disabled={submitting}
                  onClick={() => void handleSignIn(u.email)}
                  className="w-full flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 hover:border-slate-700 hover:bg-slate-800/60 px-3 py-2.5 text-left transition-colors"
                >
                  <div>
                    <div className="text-sm font-medium text-slate-200">{u.name}</div>
                    <div className="text-xs text-slate-400">{u.email} · {u.team}</div>
                  </div>
                  <span
                    className={`text-[11px] font-medium px-2 py-0.5 rounded-full border ${
                      ROLE_COLORS[u.role] ?? "bg-slate-800 text-slate-300 border-slate-700"
                    }`}
                  >
                    {u.role}
                  </span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
