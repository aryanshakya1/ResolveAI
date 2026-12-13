# ResolveAI — Database Schema Design

ResolveAI intentionally separates persistence into **two isolated SQLite databases** (both running in WAL mode with foreign keys enabled):

1. **`resolveai.db` (Platform Database)**: Stores all cases, multi-thread conversations, working memory, versioned classifications, PRDs, requirement decisions & conflicts, PR proposals, tickets, HITL approvals, follow-ups, knowledge/FTS5 index, org rules, feedback, audit logs, agent traces, and evaluation results.
2. **`collectops.db` (Target Sandbox Database)**: Stores operational data for the sample **CollectOps** application (accounts, payments, dialer logs, WhatsApp logs, sandbox config). The AI agent's `query_sandbox_db` tool connects **only** to `collectops.db` in strict read-only mode (`?mode=ro`), ensuring the agent can never bypass platform governance or corrupt `resolveai.db`.

---

## 1. Platform Database (`resolveai.db`) — Entity Relationship Diagram

```mermaid
erDiagram
    users ||--o{ cases : creates
    cases ||--|| case_working_memory : maintains
    cases ||--o{ conversations : contains
    conversations ||--o{ messages : holds
    cases ||--o{ classification_history : tracks
    cases ||--o{ prd_versions : produces
    prd_versions ||--o{ requirement_decisions : anchors
    requirement_decisions ||--o{ requirement_conflicts : triggers
    cases ||--o{ pr_proposals : generates
    cases ||--o{ engineering_tickets : owns
    cases ||--o{ approval_requests : gates
    cases ||--o{ followup_jobs : schedules
    cases ||--o{ agent_runs : executes
    agent_runs ||--o{ agent_steps : logs
    cases ||--o{ feedback_events : receives
    knowledge_items ||--o{ feedback_events : created_from
    eval_runs ||--o{ eval_results : records
```

---

## 2. Platform Tables (`resolveai.db`)

### 2.1 Identity & RBAC

#### `users`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `name` | `TEXT` | `NOT NULL` | Display name (e.g., "Priya (Ops)") |
| `email` | `TEXT` | `UNIQUE, NOT NULL` | |
| `role` | `TEXT` | `NOT NULL` | `requester` \| `product_manager` \| `engineer` \| `admin` |
| `team` | `TEXT` | `NOT NULL` | e.g., `collections_ops`, `compliance`, `platform_eng` |
| `created_at` | `DATETIME` | `NOT NULL` | UTC timestamp |

---

### 2.2 Cases, Conversations & Persistent Working Memory

#### `cases`
Represents the end-to-end lifecycle of a reported bug, feature request, enhancement, config issue, or duplicate.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_key` | `TEXT` | `UNIQUE, NOT NULL` | Human-readable ID (`CASE-101`) |
| `title` | `TEXT` | `NOT NULL` | Auto-generated or refined from intake |
| `description` | `TEXT` | `NOT NULL` | Initial natural-language report |
| `created_by` | `TEXT` | `FK -> users.id` | Original requester |
| `assigned_owner_id` | `TEXT` | `FK -> users.id, NULL` | Current human owner if escalated/assigned |
| `status` | `TEXT` | `NOT NULL` | `intake` \| `investigating` \| `pm_discovery` \| `awaiting_human` \| `in_delivery` \| `awaiting_validation` \| `resolved` \| `reopened` \| `escalated` \| `closed` |
| `current_category` | `TEXT` | `NULL` | `bug` \| `new_feature` \| `enhancement` \| `config_or_ops` \| `duplicate` |
| `current_disposition` | `TEXT` | `NOT NULL DEFAULT 'standard'` | `standard` \| `intentional_compliance` \| `needs_clarification` \| `wont_fix` |
| `priority` | `TEXT` | `NOT NULL DEFAULT 'medium'` | `low` \| `medium` \| `high` \| `critical` |
| `duplicate_of_case_id` | `TEXT` | `FK -> cases.id, NULL` | Populated if classified as `duplicate` |
| `current_mode` | `TEXT` | `NOT NULL DEFAULT 'intake_triage'` | Active agent mode profile |
| `created_at` | `DATETIME` | `NOT NULL` | |
| `updated_at` | `DATETIME` | `NOT NULL` | |

#### `case_working_memory`
Structured belief state updated across turns and across conversation threads so the agent never loses facts or asks redundant questions.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `case_id` | `TEXT` | `PK, FK -> cases.id` | 1:1 with `cases` |
| `known_facts_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | `[{fact, source, confidence, added_at}]` |
| `assumptions_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | `[{assumption, status: unverified\|challenged\|refuted\|confirmed, evidence}]` |
| `open_questions_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | `[{id, question, asked_at, answered: bool, answer}]` |
| `hypotheses_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | `[{hypothesis, status: untested\|confirmed\|refuted, evidence}]` |
| `missing_dimensions_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | List of missing info dimensions |
| `sufficiency_score` | `REAL` | `NOT NULL DEFAULT 0.0` | `0.0` to `1.0` |
| `fix_attempts_count` | `INTEGER` | `NOT NULL DEFAULT 0` | Bounded retry counter for autonomous patches |
| `updated_at` | `DATETIME` | `NOT NULL` | |

#### `conversations`
Supports multiple conversation threads per case (e.g., Ops requester thread + Stakeholder B input thread).
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `title` | `TEXT` | `NOT NULL` | e.g., "Primary Intake", "Compliance Review" |
| `participant_ids_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | User IDs participating in thread |
| `rolling_summary` | `TEXT` | `NULL` | Compressed summary of turns older than window |
| `last_summarized_msg_id` | `TEXT` | `NULL` | Pointer for incremental compaction |
| `created_at` | `DATETIME` | `NOT NULL` | |

#### `messages`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `conversation_id` | `TEXT` | `FK -> conversations.id, NOT NULL` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | Indexed for fast case-wide queries |
| `sender_type` | `TEXT` | `NOT NULL` | `user` \| `agent` \| `system` |
| `sender_user_id` | `TEXT` | `FK -> users.id, NULL` | Null when `agent` or `system` |
| `content` | `TEXT` | `NOT NULL` | Message markdown/text |
| `metadata_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '{}'` | Cited evidence, suggested actions, run ID |
| `created_at` | `DATETIME` | `NOT NULL` | |

---

### 2.3 Classification & Re-evaluation History

#### `classification_history`
Immutable versioned trail of every classification and revision.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `version` | `INTEGER` | `NOT NULL` | Sequential per case (`1, 2, ...`) |
| `previous_category` | `TEXT` | `NULL` | |
| `new_category` | `TEXT` | `NOT NULL` | `bug` \| `new_feature` \| `enhancement` \| `config_or_ops` \| `duplicate` |
| `previous_disposition` | `TEXT` | `NULL` | |
| `new_disposition` | `TEXT` | `NOT NULL` | `standard` \| `intentional_compliance` \| `needs_clarification` \| `wont_fix` |
| `confidence` | `REAL` | `NOT NULL` | `0.0` to `1.0` |
| `reasoning` | `TEXT` | `NOT NULL` | Human-readable explanation |
| `evidence_refs_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | IDs/paths of logs, DB rows, rules supporting change |
| `triggered_by` | `TEXT` | `NOT NULL` | `agent` \| `human_feedback` \| `human_override` |
| `created_at` | `DATETIME` | `NOT NULL` | |

---

### 2.4 Product Requirements, Decision Ledger & Conflicts

#### `prd_versions`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `version_number` | `INTEGER` | `NOT NULL` | `1, 2, ...` |
| `title` | `TEXT` | `NOT NULL` | |
| `status` | `TEXT` | `NOT NULL` | `draft` \| `pending_approval` \| `approved` \| `superseded` \| `conflicted` |
| `content_json` | `TEXT` (JSON) | `NOT NULL` | Structured sections: `problem_statement`, `affected_users`, `business_impact`, `existing_capabilities`, `alternatives_explored`, `functional_requirements`, `non_functional_constraints`, `edge_cases`, `success_metrics`, `acceptance_criteria`, `open_questions` |
| `markdown_rendered` | `TEXT` | `NOT NULL` | Exportable implementation-ready markdown |
| `created_by` | `TEXT` | `NOT NULL` | `agent` or user ID |
| `approved_by` | `TEXT` | `FK -> users.id, NULL` | |
| `approved_at` | `DATETIME` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |

#### `requirement_decisions`
Atomic Decision Ledger so agreed requirements are preserved across PRD iterations and conflicts are detected deterministically.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `decision_key` | `TEXT` | `NOT NULL` | e.g., `DEC-01` (unique per case) |
| `prd_version_id` | `TEXT` | `FK -> prd_versions.id, NULL` | |
| `topic` | `TEXT` | `NOT NULL` | Normalized topic key (e.g., `export_pii_handling`) |
| `statement` | `TEXT` | `NOT NULL` | Exact requirement/decision statement |
| `stakeholder_id` | `TEXT` | `FK -> users.id, NOT NULL` | Who proposed/agreed to it |
| `status` | `TEXT` | `NOT NULL` | `proposed` \| `agreed` \| `superseded` \| `conflicted` |
| `rationale` | `TEXT` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |
| `updated_at` | `DATETIME` | `NOT NULL` | |

#### `requirement_conflicts`
Explicitly captures contradictory stakeholder inputs without overwriting agreed decisions.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `conflict_key` | `TEXT` | `NOT NULL` | e.g., `CONF-01` |
| `existing_decision_id` | `TEXT` | `FK -> requirement_decisions.id, NOT NULL` | Preserved agreed decision |
| `conflicting_stakeholder_id` | `TEXT` | `FK -> users.id, NOT NULL` | Second stakeholder |
| `conflicting_statement` | `TEXT` | `NOT NULL` | Contradicting requirement text |
| `conflicting_message_id` | `TEXT` | `FK -> messages.id, NULL` | Source message |
| `related_org_rule_id` | `TEXT` | `FK -> org_rules.id, NULL` | If a compliance/business rule applies |
| `analysis_and_options_json` | `TEXT` (JSON) | `NOT NULL` | AI trade-off analysis & resolution options |
| `status` | `TEXT` | `NOT NULL` | `open` \| `resolved_keep_existing` \| `resolved_adopt_new` \| `resolved_compromise` |
| `resolution_note` | `TEXT` | `NULL` | |
| `resolved_by` | `TEXT` | `FK -> users.id, NULL` | |
| `resolved_at` | `DATETIME` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |

---

### 2.5 Engineering Proposals, Tickets & Escalations

#### `pr_proposals`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `branch_name` | `TEXT` | `NOT NULL` | e.g., `fix/case-101-dashboard-timezone` |
| `base_branch` | `TEXT` | `NOT NULL DEFAULT 'main'` | |
| `title` | `TEXT` | `NOT NULL` | |
| `root_cause_summary` | `TEXT` | `NOT NULL` | |
| `diff_patch` | `TEXT` | `NOT NULL` | Unified git diff |
| `files_changed_json` | `TEXT` (JSON) | `NOT NULL` | `["services/dashboard.py", "tests/test_dashboard.py"]` |
| `test_command` | `TEXT` | `NOT NULL` | e.g., `pytest tests/test_dashboard.py` |
| `test_passed` | `BOOLEAN` | `NOT NULL` | |
| `test_output` | `TEXT` | `NOT NULL` | Captured stdout/stderr |
| `attempt_number` | `INTEGER` | `NOT NULL DEFAULT 1` | Tracks patch attempts |
| `status` | `TEXT` | `NOT NULL` | `pending_review` \| `approved` \| `rejected` \| `merged` \| `failed_tests` |
| `reviewed_by` | `TEXT` | `FK -> users.id, NULL` | |
| `review_comment` | `TEXT` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |
| `updated_at` | `DATETIME` | `NOT NULL` | |

#### `engineering_tickets`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `ticket_key` | `TEXT` | `UNIQUE, NOT NULL` | e.g., `ENG-204` |
| `prd_version_id` | `TEXT` | `FK -> prd_versions.id, NULL` | |
| `pr_proposal_id` | `TEXT` | `FK -> pr_proposals.id, NULL` | |
| `title` | `TEXT` | `NOT NULL` | |
| `description` | `TEXT` | `NOT NULL` | |
| `ticket_type` | `TEXT` | `NOT NULL` | `bug_fix` \| `feature_task` \| `escalation` \| `config_change` |
| `priority` | `TEXT` | `NOT NULL` | `low` \| `medium` \| `high` \| `critical` |
| `status` | `TEXT` | `NOT NULL` | `open` \| `in_progress` \| `blocked` \| `in_review` \| `awaiting_validation` \| `done` \| `reopened` |
| `assignee_id` | `TEXT` | `FK -> users.id, NULL` | |
| `acceptance_criteria_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | |
| `dependencies_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | Ticket keys or external deps |
| `blocker_reason` | `TEXT` | `NULL` | |
| `escalation_dossier_json` | `TEXT` (JSON) | `NULL` | Complete RCA, failed diffs, logs, hypotheses when escalated |
| `created_at` | `DATETIME` | `NOT NULL` | |
| `updated_at` | `DATETIME` | `NOT NULL` | |

---

### 2.6 HITL Approvals, Ownership Follow-ups & Notifications

#### `approval_requests`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `gate_type` | `TEXT` | `NOT NULL` | `approve_prd` \| `merge_pr` \| `resolve_conflict` \| `config_change` \| `validate_delivery` |
| `target_entity_type` | `TEXT` | `NOT NULL` | `prd_version` \| `pr_proposal` \| `requirement_conflict` \| `sandbox_config` \| `ticket` |
| `target_entity_id` | `TEXT` | `NOT NULL` | |
| `required_role` | `TEXT` | `NOT NULL` | `product_manager` \| `engineer` \| `admin` \| `requester` |
| `summary` | `TEXT` | `NOT NULL` | Concise decision prompt for reviewer |
| `payload_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '{}'` | |
| `status` | `TEXT` | `NOT NULL DEFAULT 'pending'` | `pending` \| `approved` \| `rejected` \| `expired` |
| `decided_by` | `TEXT` | `FK -> users.id, NULL` | |
| `decision_note` | `TEXT` | `NULL` | |
| `decided_at` | `DATETIME` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |

#### `followup_jobs`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `ticket_id` | `TEXT` | `FK -> engineering_tickets.id, NULL` | |
| `approval_id` | `TEXT` | `FK -> approval_requests.id, NULL` | |
| `job_type` | `TEXT` | `NOT NULL` | `nudge_approval` \| `check_blocker` \| `requester_update` \| `post_delivery_validation` |
| `target_user_id` | `TEXT` | `FK -> users.id, NULL` | |
| `scheduled_for` | `DATETIME` | `NOT NULL` | |
| `status` | `TEXT` | `NOT NULL DEFAULT 'pending'` | `pending` \| `executed` \| `cancelled` \| `failed` |
| `result_note` | `TEXT` | `NULL` | |
| `executed_at` | `DATETIME` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |

#### `notifications`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `user_id` | `TEXT` | `FK -> users.id, NOT NULL` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `title` | `TEXT` | `NOT NULL` | |
| `body` | `TEXT` | `NOT NULL` | |
| `channel` | `TEXT` | `NOT NULL DEFAULT 'in_app'` | `in_app` \| `simulated_slack` |
| `is_read` | `BOOLEAN` | `NOT NULL DEFAULT 0` | |
| `created_at` | `DATETIME` | `NOT NULL` | |

---

### 2.7 Knowledge Base, Org Rules & Continuous Learning

#### `knowledge_items` & `knowledge_fts`
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `kind` | `TEXT` | `NOT NULL` | `resolved_bug` \| `product_doc` \| `historical_prd` \| `human_correction` \| `runbook` |
| `title` | `TEXT` | `NOT NULL` | |
| `content` | `TEXT` | `NOT NULL` | |
| `domain_tags_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | e.g., `["dashboard", "collections", "payments"]` |
| `source_case_id` | `TEXT` | `FK -> cases.id, NULL` | |
| `status` | `TEXT` | `NOT NULL DEFAULT 'active'` | `active` \| `superseded` \| `conflicted` \| `deprecated` |
| `superseded_by_id` | `TEXT` | `FK -> knowledge_items.id, NULL` | Tracks outdated info replacement |
| `trust_score` | `REAL` | `NOT NULL DEFAULT 1.0` | Adjusted by human feedback |
| `created_at` | `DATETIME` | `NOT NULL` | |
| `updated_at` | `DATETIME` | `NOT NULL` | |

- **`knowledge_fts`**: `CREATE VIRTUAL TABLE knowledge_fts USING fts5(item_id UNINDEXED, title, content, tags);` kept synchronized via application repository methods for fast BM25 lexical search.

#### `org_rules`
Authoritative organization business and compliance rules.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `rule_key` | `TEXT` | `UNIQUE, NOT NULL` | e.g., `RULE-COMP-1900` |
| `category` | `TEXT` | `NOT NULL` | `compliance` \| `business_logic` \| `security` \| `sla` |
| `title` | `TEXT` | `NOT NULL` | |
| `rule_text` | `TEXT` | `NOT NULL` | Exact rule description |
| `enforcement_level` | `TEXT` | `NOT NULL` | `mandatory` \| `advisory` |
| `domain_tags_json` | `TEXT` (JSON) | `NOT NULL DEFAULT '[]'` | e.g., `["dialer", "calling_hours", "rbi"]` |
| `is_active` | `BOOLEAN` | `NOT NULL DEFAULT 1` | |
| `created_by` | `TEXT` | `FK -> users.id, NOT NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |
| `updated_at` | `DATETIME` | `NOT NULL` | |

#### `feedback_events`
Captures human corrections when the AI makes an incorrect decision.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NOT NULL` | |
| `agent_run_id` | `TEXT` | `FK -> agent_runs.id, NULL` | |
| `target_type` | `TEXT` | `NOT NULL` | `classification` \| `rca` \| `prd` \| `response` |
| `target_id` | `TEXT` | `NOT NULL` | |
| `submitted_by` | `TEXT` | `FK -> users.id, NOT NULL` | |
| `is_correct` | `BOOLEAN` | `NOT NULL` | |
| `correction_note` | `TEXT` | `NOT NULL` | What the AI got wrong and the right rule/fact |
| `generated_knowledge_id` | `TEXT` | `FK -> knowledge_items.id, NULL` | Linked learning item created from feedback |
| `created_at` | `DATETIME` | `NOT NULL` | |

---

### 2.8 Observability, Audit Trail & AI Evaluations

#### `agent_runs` & `agent_steps`
- **`agent_runs`**: `id`, `case_id`, `conversation_id`, `trigger_message_id`, `acting_user_id`, `mode_start`, `mode_end`, `model_tier`, `status` (`running` | `completed` | `awaiting_human` | `failed`), `total_tokens`, `total_cost_usd`, `total_latency_ms`, `error_message`, `started_at`, `ended_at`.
- **`agent_steps`**: `id`, `agent_run_id`, `step_index`, `step_type` (`llm_call` | `tool_call` | `state_transition` | `error_recovery`), `model_name`, `tool_name`, `input_json`, `output_json`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `latency_ms`, `status` (`ok` | `error` | `blocked_rbac`), `created_at`.

#### `audit_events` (Append-Only — Enforced via App & SQLite Triggers)
Protected at both the application layer (insert-only repository methods) and database layer (`BEFORE UPDATE` and `BEFORE DELETE` SQLite triggers calling `RAISE(ABORT, 'audit_events is append-only')`).
PRD versions (`prd_versions`) and `requirement_decisions` are committed inside atomic SQLite transactions so partial or silent overwrites cannot occur.
| Column | Type | Constraints | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `TEXT` (UUID) | `PK` | |
| `case_id` | `TEXT` | `FK -> cases.id, NULL` | |
| `actor_type` | `TEXT` | `NOT NULL` | `user` \| `agent` \| `scheduler` \| `system` |
| `actor_id` | `TEXT` | `NOT NULL` | User ID or `agent:<mode>` |
| `action` | `TEXT` | `NOT NULL` | e.g., `classification.updated`, `pr.merged`, `conflict.flagged` |
| `entity_type` | `TEXT` | `NOT NULL` | |
| `entity_id` | `TEXT` | `NOT NULL` | |
| `before_json` | `TEXT` (JSON) | `NULL` | |
| `after_json` | `TEXT` (JSON) | `NULL` | |
| `reason` | `TEXT` | `NULL` | |
| `created_at` | `DATETIME` | `NOT NULL` | |

#### `eval_runs` & `eval_results`
- **`eval_runs`**: `id`, `suite_name`, `model_config_json`, `total_cases`, `passed_cases`, `avg_latency_ms`, `total_cost_usd`, `metrics_summary_json`, `created_at`.
- **`eval_results`**: `id`, `eval_run_id`, `scenario_id`, `scenario_name`, `passed`, `scores_json`, `failure_reasons_json`, `trace_case_id`, `latency_ms`, `cost_usd`, `created_at`.

---

## 3. Target Sandbox Database (`collectops.db`)

Represents a realistic Collections & Operations domain to ground Scenarios 1–5 in live SQL queries, logs, and code.

| Table | Key Columns | Purpose |
| :--- | :--- | :--- |
| `accounts` | `id`, `customer_name`, `phone`, `pan_masked`, `region`, `timezone`, `dpd_bucket`, `amount_due_paise`, `assigned_agent_id`, `status` | Borrower loan accounts across regions (`MUMBAI`, `DELHI`, `BLR`) |
| `payments` | `id`, `account_id`, `amount_paise`, `status` (`SETTLED`, `PENDING_SETTLEMENT`, `FAILED`, `REVERSED`), `payment_mode`, `collected_at_utc`, `settled_at_utc`, `team_region` | Seeded with UTC/IST boundary and `PENDING_SETTLEMENT` edge cases for **Scenario 1** |
| `dialer_logs` | `id`, `account_id`, `agent_id`, `attempted_at_utc`, `customer_local_time`, `outcome` (`CONNECTED`, `NO_ANSWER`, `BLOCKED_COMPLIANCE_WINDOW`, `FAILED`), `duration_sec`, `after_call_work_sec`, `error_code`, `error_message` | Provides compliance-block logs for **Scenario 3** and high ACW (After-Call Work) metrics for **Scenario 2** |
| `whatsapp_logs` | `id`, `account_id`, `payment_id`, `template_name`, `event_type`, `status` (`SENT`, `FAILED`, `SKIPPED_DUPLICATE`), `error_message`, `created_at_utc` | Supports notification bug / **Scenario 5** test failure & escalation demos |
| `sandbox_config` | `key` (`PK`), `value`, `description`, `updated_at` | Stores `CALL_WINDOW_START=08:00`, `CALL_WINDOW_END=19:00`, `DASHBOARD_TIMEZONE=Asia/Kolkata`, `WHATSAPP_RETRY_LIMIT=3` |

---

## 4. Indexing Strategy
- `cases(status, updated_at)`, `cases(created_by)`
- `messages(case_id, created_at)`, `messages(conversation_id, created_at)`
- `classification_history(case_id, version)`
- `requirement_decisions(case_id, status, topic)`
- `approval_requests(status, required_role)`
- `followup_jobs(status, scheduled_for)`
- `agent_steps(agent_run_id, step_index)`
- `audit_events(case_id, created_at)`
- `payments(collected_at_utc, status, team_region)` in `collectops.db`
