import type {
  ApprovalItem,
  CaseDetail,
  CaseMessage,
  CaseSummary,
  DashboardOverview,
  PrdVersionItem,
  RequirementConflictItem,
  RequirementDecisionItem,
  User,
} from "./types";

const TOKEN_KEY = "resolveai_bearer_token";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(path, { ...init, headers });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) detail = String(data.detail);
    } catch {
      // ignore parse errors
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  demoUsers: () => request<User[]>("/api/auth/demo-users"),
  login: (email: string) =>
    request<{ access_token: string; user: User }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email }),
    }),
  logout: () => request<{ status: string }>("/api/auth/logout", { method: "POST" }),
  me: () => request<User>("/api/auth/me"),

  dashboardOverview: () => request<DashboardOverview>("/api/dashboard/overview"),

  listCases: (params?: { status?: string; search?: string }) => {
    const qs = new URLSearchParams();
    if (params?.status) qs.set("status", params.status);
    if (params?.search) qs.set("search", params.search);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<{ cases: CaseSummary[] }>(`/api/cases${suffix}`);
  },
  createCase: (payload: {
    title?: string;
    description: string;
    priority: string;
    run_agent?: boolean;
  }) =>
    request<{ case: CaseSummary; conversation_id: string }>("/api/cases", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getCase: (id: string) => request<CaseDetail>(`/api/cases/${id}`),
  updateCase: (
    id: string,
    payload: { status?: string; priority?: string; assigned_owner_id?: string | null }
  ) =>
    request<{ case: CaseSummary }>(`/api/cases/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  postMessage: (id: string, content: string, runAgent = true) =>
    request<{ message: CaseMessage; agent_message?: CaseMessage | null }>(
      `/api/cases/${id}/messages`,
      {
        method: "POST",
        body: JSON.stringify({ content, run_agent: runAgent }),
      }
    ),

  agentStatus: () =>
    request<{
      provider: string;
      is_replay_mode: boolean;
      model_fast: string;
      model_reasoning: string;
    }>("/api/agent/status"),
  runAgent: (caseId: string) =>
    request<{ run: { id: string; status: string } }>("/api/agent/run", {
      method: "POST",
      body: JSON.stringify({ case_id: caseId }),
    }),
  approveMergePr: (prId: string, comment?: string) =>
    request<{ pr_id: string; status: string; case_status: string | null }>(
      `/api/investigations/pr/${prId}/approve-merge`,
      {
        method: "POST",
        body: JSON.stringify({ comment: comment || null }),
      }
    ),
  rejectPr: (prId: string, comment?: string) =>
    request<{ pr_id: string; status: string }>(
      `/api/investigations/pr/${prId}/reject`,
      {
        method: "POST",
        body: JSON.stringify({ comment: comment || null }),
      }
    ),

  getCasePrds: (caseId: string) =>
    request<{
      case_id: string;
      prds: PrdVersionItem[];
      decisions: RequirementDecisionItem[];
      conflicts: RequirementConflictItem[];
    }>(`/api/cases/${caseId}/prds`),
  editPrd: (
    caseId: string,
    payload: { title: string; sections: Record<string, string>; change_summary: string }
  ) =>
    request<{ prd: PrdVersionItem }>(`/api/cases/${caseId}/prds`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  diffPrd: (prdId: string, otherId: string) =>
    request<{
      old_version: number;
      new_version: number;
      sections: {
        section: string;
        label: string;
        changed: boolean;
        before: string;
        after: string;
        unified_diff: string;
      }[];
    }>(`/api/prds/${prdId}/diff?other_id=${encodeURIComponent(otherId)}`),
  addPrdComment: (prdId: string, section: string, commentText: string) =>
    request<{ comment: unknown }>(`/api/prds/${prdId}/comments`, {
      method: "POST",
      body: JSON.stringify({ section, comment_text: commentText }),
    }),
  approvePrd: (prdId: string, comment?: string) =>
    request<{ prd_id: string; status: string; tickets_created: string[] }>(
      `/api/prds/${prdId}/approve`,
      {
        method: "POST",
        body: JSON.stringify({ comment: comment || null }),
      }
    ),

  listApprovals: (status?: string) =>
    request<{ approvals: ApprovalItem[] }>(
      `/api/approvals${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  approveGate: (
    approvalId: string,
    payload: { comment?: string; resolution_type?: string; resolution_note?: string }
  ) =>
    request<Record<string, unknown>>(`/api/approvals/${approvalId}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  rejectGate: (approvalId: string, comment?: string) =>
    request<Record<string, unknown>>(`/api/approvals/${approvalId}/reject`, {
      method: "POST",
      body: JSON.stringify({ comment: comment || "Rejected" }),
    }),

  searchKnowledge: (params?: { q?: string; kind?: string; status?: string; tag?: string }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.kind) qs.set("kind", params.kind);
    if (params?.status) qs.set("status", params.status);
    if (params?.tag) qs.set("tag", params.tag);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<{
      items: {
        id: string;
        kind: string;
        title: string;
        content: string;
        domain_tags: string[];
        status: string;
        superseded_by_id: string | null;
        trust_score: number;
        updated_at: string;
      }[];
      org_rules: {
        id: string;
        rule_key: string;
        category: string;
        title: string;
        rule_text: string;
        enforcement_level: string;
        domain_tags: string[];
        is_active: boolean;
      }[];
    }>(`/api/knowledge${suffix}`);
  },
  createKnowledge: (payload: {
    kind: string;
    title: string;
    content: string;
    domain_tags: string[];
    status: string;
  }) =>
    request<{ item: unknown }>("/api/knowledge", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateKnowledgeStatus: (id: string, status: string) =>
    request<{ item: unknown }>(`/api/knowledge/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  listFeedback: () =>
    request<{
      feedback: {
        id: string;
        case_id: string;
        target_type: string;
        is_correct: boolean;
        feedback_label: string;
        correction_note: string;
        submitted_by_name: string;
        created_at: string;
      }[];
    }>("/api/knowledge/feedback"),
  submitFeedback: (payload: {
    case_id: string;
    target_type: string;
    target_id: string;
    is_correct: boolean;
    feedback_label: string;
    correction_note: string;
  }) =>
    request<{ feedback: { id: string } }>("/api/knowledge/feedback", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  ownershipOverview: () =>
    request<{
      scheduler_interval_seconds: number;
      cases: {
        id: string;
        case_key: string;
        title: string;
        status: string;
        priority: string;
        assigned_owner_id: string | null;
        assigned_owner_name: string | null;
        created_by_name: string;
        is_overdue: boolean;
        updated_at: string;
      }[];
      tickets: {
        id: string;
        case_id: string;
        ticket_key: string;
        title: string;
        ticket_type: string;
        priority: string;
        status: string;
        blocker_reason: string | null;
        assignee_name: string | null;
      }[];
      followup_jobs: {
        id: string;
        case_id: string;
        job_type: string;
        status: string;
        result_note: string | null;
        scheduled_for: string;
        executed_at: string | null;
      }[];
      notifications: {
        id: string;
        case_id: string;
        title: string;
        body: string;
        channel: string;
        is_read: boolean;
        created_at: string;
      }[];
    }>("/api/ownership/overview"),
  assignCaseOwner: (caseId: string, ownerUserId: string) =>
    request<{ case_id: string; assigned_owner_name: string }>(`/api/cases/${caseId}/assign`, {
      method: "POST",
      body: JSON.stringify({ owner_user_id: ownerUserId }),
    }),
  runSchedulerNow: () =>
    request<{ executed: number; notifications_created: number }>("/api/ownership/scheduler/run", {
      method: "POST",
    }),
  markNotificationRead: (notifId: string) =>
    request<{ id: string; is_read: boolean }>(`/api/ownership/notifications/${notifId}/read`, {
      method: "POST",
    }),
  validateDelivery: (caseId: string, confirmed: boolean, feedbackNote: string) =>
    request<{ case_status: string; reopened: boolean; note: string }>(
      `/api/cases/${caseId}/validate-delivery`,
      {
        method: "POST",
        body: JSON.stringify({ confirmed, feedback_note: feedbackNote }),
      }
    ),

  listDemoScenarios: () =>
    request<{
      scenarios: {
        id: string;
        number: number;
        title: string;
        description: string;
        expected_behavior: string;
        initial_prompt: string;
        latest_case: {
          id: string;
          case_key: string;
          status: string;
          category: string | null;
          disposition: string;
        } | null;
      }[];
    }>("/api/demo/scenarios"),
  runDemoScenario: (scenarioId: string) =>
    request<{
      scenario_id: string;
      case: {
        id: string;
        case_key: string;
        status: string;
        category: string | null;
        disposition: string;
      };
      classification_history: {
        version: number;
        category: string;
        disposition: string;
        confidence: number;
        reasoning: string;
      }[];
      runs: {
        run_id: string;
        mode_start: string;
        mode_end: string | null;
        status: string;
        total_tokens: number;
        total_latency_ms: number;
        steps: {
          step_index: number;
          step_type: string;
          tool_name: string | null;
          status: string;
          latency_ms: number;
        }[];
      }[];
      artifacts: {
        pr_proposals_count: number;
        prds_count: number;
        conflicts_count: number;
        tickets_count: number;
        pending_approvals_count: number;
      };
    }>(`/api/demo/scenarios/${scenarioId}/run`, { method: "POST" }),
  resetDemoScenario: (scenarioId: string) =>
    request<{ scenario_id: string; status: string }>(
      `/api/demo/scenarios/${scenarioId}/reset`,
      { method: "POST" }
    ),

  runEvaluations: () =>
    request<{
      eval_run_id: string;
      suite_name: string;
      total_cases: number;
      passed_cases: number;
      failed_cases: number;
      avg_latency_ms: number;
      metrics_summary: Record<string, unknown>;
      results: {
        eval_id: string;
        scenario_name: string;
        scenario_input: string;
        expected_behavior: string;
        actual_behavior: string;
        evidence: string;
        passed: boolean;
        failure_reasons: string[];
        trace_case_id: string | null;
        latency_ms: number;
      }[];
      created_at: string;
    }>("/api/evaluations/run", { method: "POST" }),
  getEvaluationResults: () =>
    request<{
      latest_run: {
        eval_run_id: string;
        suite_name: string;
        total_cases: number;
        passed_cases: number;
        failed_cases: number;
        avg_latency_ms: number;
        metrics_summary: Record<string, unknown>;
        results: {
          eval_id: string;
          scenario_name: string;
          scenario_input: string;
          expected_behavior: string;
          actual_behavior: string;
          evidence: string;
          passed: boolean;
          failure_reasons: string[];
          trace_case_id: string | null;
          latency_ms: number;
        }[];
        created_at: string;
      } | null;
    }>("/api/evaluations/results"),

  sandboxSummary: (region?: string) =>
    request<{
      business_date_ist: string;
      query_date_used: string;
      total_collected_inr: number;
      by_region: { region: string; tx_count: number; total_inr: number }[];
    }>(`/sandbox-api/dashboard/summary${region ? `?region=${region}` : ""}`),
  sandboxDialerMetrics: () =>
    request<{
      total_attempts: number;
      connected_calls: number;
      blocked_compliance: number;
      avg_talk_sec: number;
      avg_acw_sec: number;
    }>("/sandbox-api/dialer/metrics"),
  sandboxConfig: () =>
    request<{ config: { key: string; value: string; description: string }[] }>(
      "/sandbox-api/config"
    ),
  sandboxLogs: () =>
    request<{ logs: Record<string, unknown>[] }>("/sandbox-api/logs"),
  sandboxReset: () =>
    request<{ status: string }>("/sandbox-api/reset", { method: "POST" }),
};
