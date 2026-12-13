import { useEffect, useState } from "react";
import {
  Activity,
  BookOpen,
  CheckSquare,
  FlaskConical,
  LayoutDashboard,
  List,
  LogOut,
  MessageSquare,
  Server,
  ShieldCheck,
  Users,
} from "lucide-react";
import { api, getStoredToken, setStoredToken } from "./api";
import LoginView from "./components/LoginView";
import ApprovalsInbox from "./pages/ApprovalsInbox";
import CaseConsole from "./pages/CaseConsole";
import DemoLab from "./pages/DemoLab";
import KnowledgeRules from "./pages/KnowledgeRules";
import OverviewDashboard from "./pages/OverviewDashboard";
import OwnershipFollowups from "./pages/OwnershipFollowups";
import RequestsList from "./pages/RequestsList";
import SandboxMonitor from "./pages/SandboxMonitor";
import type { User } from "./types";

type NavTab =
  | "overview"
  | "workspace"
  | "requests"
  | "sandbox"
  | "approvals"
  | "ownership"
  | "knowledge"
  | "demolab"
  | "evals";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [activeTab, setActiveTab] = useState<NavTab>("overview");
  const [selectedCaseId, setSelectedCaseId] = useState<string | null>(null);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setAuthChecking(false);
      return;
    }
    api
      .me()
      .then(setUser)
      .catch(() => {
        setStoredToken(null);
        setUser(null);
      })
      .finally(() => setAuthChecking(false));
  }, []);

  function handleLogin(token: string, loggedInUser: User) {
    setStoredToken(token);
    setUser(loggedInUser);
  }

  async function handleLogout() {
    try {
      await api.logout();
    } catch {
      // clear local session regardless
    }
    setStoredToken(null);
    setUser(null);
    setSelectedCaseId(null);
  }

  function openCase(caseId: string) {
    setSelectedCaseId(caseId);
    setActiveTab("workspace");
  }

  if (authChecking) {
    return (
      <div className="min-h-screen bg-slate-950 text-slate-400 flex items-center justify-center text-sm">
        Verifying session...
      </div>
    );
  }

  if (!user) {
    return <LoginView onLogin={handleLogin} />;
  }

  const navItems: { id: NavTab; label: string; icon: typeof LayoutDashboard; ready: boolean }[] = [
    { id: "overview", label: "Overview", icon: LayoutDashboard, ready: true },
    { id: "workspace", label: "AI Workspace", icon: MessageSquare, ready: true },
    { id: "requests", label: "All Requests", icon: List, ready: true },
    { id: "sandbox", label: "CollectOps Sandbox", icon: Server, ready: true },
    { id: "approvals", label: "Approvals & Conflicts", icon: CheckSquare, ready: true },
    { id: "ownership", label: "Ownership & Follow-ups", icon: Users, ready: true },
    { id: "knowledge", label: "Knowledge & Rules", icon: BookOpen, ready: true },
    { id: "demolab", label: "Demo Lab", icon: FlaskConical, ready: true },
    { id: "evals", label: "Traces & Evals", icon: Activity, ready: false },
  ];

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex">
      {/* Sidebar */}
      <aside className="w-60 border-r border-slate-800 bg-slate-900/60 flex flex-col">
        <div className="h-14 px-4 border-b border-slate-800 flex items-center gap-2.5">
          <ShieldCheck className="w-5 h-5 text-emerald-400" />
          <span className="font-semibold text-sm tracking-tight">ResolveAI</span>
        </div>
        <nav className="flex-1 p-2.5 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`w-full flex items-center justify-between rounded-lg px-3 py-2 text-xs font-medium transition-colors ${
                  active
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                    : "text-slate-400 hover:text-slate-200 hover:bg-slate-800/60 border border-transparent"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="w-4 h-4" />
                  {item.label}
                </span>
                {!item.ready && (
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-500">
                    Next
                  </span>
                )}
              </button>
            );
          })}
        </nav>
        <div className="p-3 border-t border-slate-800 text-[11px] text-slate-500">
          ResolveAI · Hours 2–5 Shell
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        <header className="h-14 px-6 border-b border-slate-800 bg-slate-900/40 flex items-center justify-between">
          <div className="text-xs text-slate-400">
            Workspace: <span className="text-slate-200 font-medium">CollectOps Engineering</span>
          </div>
          <div className="flex items-center gap-3">
            <div className="text-right">
              <div className="text-xs font-medium text-slate-200">{user.name}</div>
              <div className="text-[11px] font-mono text-emerald-400">{user.role}</div>
            </div>
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 hover:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-300"
            >
              <LogOut className="w-3.5 h-3.5" />
              Logout
            </button>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto">
          {activeTab === "overview" && (
            <OverviewDashboard
              onSelectCase={openCase}
              onGoToWorkspace={() => setActiveTab("workspace")}
            />
          )}
          {activeTab === "workspace" && (
            <CaseConsole
              currentUser={user}
              selectedCaseId={selectedCaseId}
              onSelectCase={setSelectedCaseId}
            />
          )}
          {activeTab === "requests" && <RequestsList onSelectCase={openCase} />}
          {activeTab === "sandbox" && <SandboxMonitor />}
          {activeTab === "approvals" && (
            <ApprovalsInbox currentUser={user} onSelectCase={openCase} />
          )}
          {activeTab === "ownership" && (
            <OwnershipFollowups currentUser={user} onSelectCase={openCase} />
          )}
          {activeTab === "knowledge" && <KnowledgeRules currentUser={user} />}
          {activeTab === "demolab" && <DemoLab onSelectCase={openCase} />}
          {activeTab === "evals" && (
            <div className="p-8">
              <div className="max-w-lg rounded-xl border border-slate-800 bg-slate-900/60 p-6 space-y-2">
                <h3 className="text-sm font-semibold text-slate-200">
                  Module Scheduled in Next Phases (Hours 5–22)
                </h3>
                <p className="text-xs text-slate-400">
                  Per the phased 24-hour schedule, autonomous orchestration, HITL approvals,
                  knowledge learning, Demo Lab, and the 20-case eval suite are implemented in Hours
                  5–22.
                </p>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
