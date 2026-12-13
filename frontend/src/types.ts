export interface User {
  id: string;
  name: string;
  email: string;
  role: "requester" | "product_manager" | "engineer" | "admin";
  team: string;
  capabilities: string[];
}

export interface DashboardOverview {
  viewer_role: string;
  kpis: {
    total_requests: number;
    open_bugs: number;
    active_prds: number;
    resolved_autonomously: number;
    pending_approvals: number;
    escalated_issues: number;
    avg_resolution_hours: number | null;
    ai_success_rate: number | null;
  };
  status_distribution: { status: string; count: number }[];
  category_distribution: { category: string; count: number }[];
  recent_activity: {
    id: string;
    case_id: string | null;
    actor_type: string;
    actor_name: string;
    action: string;
    entity_type: string;
    reason: string | null;
    created_at: string;
  }[];
  recently_resolved: {
    id: string;
    case_key: string;
    title: string;
    current_category: string | null;
    status: string;
    updated_at: string;
  }[];
  pending_actions: {
    id: string;
    case_id: string;
    gate_type: string;
    required_role: string;
    summary: string;
    created_at: string;
  }[];
  agent_executions: {
    id: string;
    case_id: string;
    mode_start: string;
    mode_end: string | null;
    model_tier: string;
    status: string;
    total_tokens: number;
    total_cost_usd: number;
    total_latency_ms: number;
    started_at: string;
  }[];
}

export interface CaseSummary {
  id: string;
  case_key: string;
  title: string;
  description: string;
  status: string;
  current_category: string | null;
  current_disposition: string;
  priority: string;
  current_mode: string;
  created_by: string;
  created_by_name: string;
  assigned_owner_id: string | null;
  assigned_owner_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface CaseMessage {
  id: string;
  conversation_id: string;
  sender_type: "user" | "agent" | "system";
  sender_user_id: string | null;
  sender_name: string;
  sender_role: string;
  content: string;
  metadata?: {
    agent_run_id?: string;
    provider?: string;
    model_name?: string;
    is_replay_mode?: boolean;
    tools_used?: string[];
    category?: string;
    disposition?: string;
  };
  created_at: string;
}

export interface WorkingMemory {
  known_facts: { fact: string; source: string; confidence: number; added_at: string }[];
  assumptions: { assumption: string; status: string; evidence?: string }[];
  open_questions: { id: string; question: string; answered: boolean }[];
  hypotheses: { hypothesis: string; status: string; evidence?: string }[];
  missing_dimensions: string[];
  sufficiency_score: number;
  fix_attempts_count: number;
  updated_at: string | null;
}

export interface AuditItem {
  id: string;
  actor_type: string;
  actor_id: string;
  actor_name: string;
  action: string;
  entity_type: string;
  entity_id: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  reason: string | null;
  created_at: string;
}

export interface AgentStepItem {
  id: string;
  step_index: number;
  step_type: string;
  model_name: string | null;
  tool_name: string | null;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  latency_ms: number;
  status: string;
}

export interface AgentRunItem {
  id: string;
  mode_start: string;
  mode_end: string | null;
  model_tier: string;
  status: string;
  total_tokens: number;
  total_cost_usd: number;
  total_latency_ms: number;
  error_message: string | null;
  started_at: string;
  steps: AgentStepItem[];
}

export interface PrProposalItem {
  id: string;
  branch_name: string;
  title: string;
  root_cause_summary: string;
  files_changed: string[];
  test_command: string;
  test_passed: boolean;
  attempt_number: number;
  status: string;
  review_comment: string | null;
  diff_patch: string;
  test_output: string;
  created_at: string;
}

export interface EscalationDossier {
  original_report: string;
  case_key: string;
  classification_history: { version: number; category: string; disposition: string; confidence: number; reasoning: string }[];
  investigation_timeline: { step_index: number; step_type: string; tool_name: string | null; status: string; latency_ms: number }[];
  hypotheses_considered: unknown[];
  unresolved_reason: string;
  patch_attempts: {
    attempt_number: number;
    branch_name: string;
    files_changed: string[];
    diff_patch: string;
    test_command: string;
    test_passed: boolean;
    test_output: string;
  }[];
  remaining_risks: string[];
  recommended_next_steps: string[];
}

export interface PrdCommentItem {
  id: string;
  author_id: string;
  author_name: string;
  author_role: string;
  section: string;
  comment_text: string;
  created_at: string;
}

export interface PrdVersionItem {
  id: string;
  case_id: string;
  version_number: number;
  title: string;
  status: string;
  sections: Record<string, string>;
  markdown_rendered: string;
  change_summary: string | null;
  created_by_name: string;
  approved_by_name: string | null;
  approved_at: string | null;
  created_at: string;
  comments: PrdCommentItem[];
}

export interface RequirementDecisionItem {
  id: string;
  decision_key: string;
  topic: string;
  statement: string;
  stakeholder_name: string;
  status: string;
  rationale: string | null;
  created_at: string;
}

export interface RequirementConflictItem {
  id: string;
  conflict_key: string;
  existing_decision_id: string;
  conflicting_stakeholder_name: string;
  conflicting_statement: string;
  analysis: {
    affected_topic: string;
    existing_statement: string;
    conflicting_statement: string;
    mandatory_rule_key: string | null;
    options: {
      resolution_type: string;
      label: string;
      compliant: boolean;
      blocked_reason: string | null;
    }[];
  };
  status: string;
  resolution_note: string | null;
  created_at: string;
}

export interface ApprovalItem {
  id: string;
  case_id: string;
  case_key: string;
  case_title: string;
  gate_type: string;
  target_entity_type: string;
  target_entity_id: string;
  required_role: string;
  summary: string;
  status: string;
  decided_by_name: string | null;
  decision_note: string | null;
  created_at: string;
  conflict?: {
    id: string;
    conflict_key: string;
    status: string;
    existing_decision_key: string | null;
    existing_statement: string | null;
    existing_stakeholder: string | null;
    conflicting_statement: string;
    conflicting_stakeholder: string;
    analysis: RequirementConflictItem["analysis"];
    resolution_note: string | null;
  };
}

export interface CaseDetail {
  case: CaseSummary;
  working_memory: WorkingMemory;
  messages: CaseMessage[];
  classification_history: {
    id: string;
    version: number;
    previous_category: string | null;
    new_category: string;
    new_disposition: string;
    confidence: number;
    reasoning: string;
    evidence_refs: string[];
    created_at: string;
  }[];
  audit_timeline: AuditItem[];
  approvals: { id: string; gate_type: string; required_role: string; summary: string; status: string }[];
  tickets: {
    id: string;
    ticket_key: string;
    title: string;
    ticket_type?: string;
    status: string;
    priority: string;
    escalation_dossier?: EscalationDossier | null;
  }[];
  pr_proposals: PrProposalItem[];
  agent_runs: AgentRunItem[];
}
