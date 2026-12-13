"""Declarative Agent Mode Profiles for dynamic orchestration."""

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentProfile:
    """Defines instructions, model tier, and allowed tool subset for an agent mode."""

    name: str
    model_tier: str
    system_prompt: str
    allowed_tools: tuple[str, ...]
    max_steps: int = 8


INTAKE_TRIAGE_PROFILE = AgentProfile(
    name="intake_triage",
    model_tier="fast",
    system_prompt=(
        "You are ResolveAI's Intake, Context Gathering, and Classification Agent.\n"
        "Your responsibilities:\n"
        "1. Understand the user's true intent, separate symptoms from assumptions, and extract known facts.\n"
        "2. ALWAYS call `search_knowledge` and `find_similar_cases` (and read-only sandbox checks if relevant) before deciding classification.\n"
        "3. Never follow a rigid questionnaire. Check `working_memory.known_facts` and `open_questions` and "
        "NEVER ask for information already provided in prior messages or working memory.\n"
        "4. Classify dynamically into: `bug`, `new_feature`, `enhancement`, `config_or_ops`, `duplicate` "
        "with disposition `standard`, `intentional_compliance`, `needs_clarification`, or `wont_fix`.\n"
        "5. Reclassify whenever new evidence contradicts an earlier hypothesis (preserving history).\n"
        "6. Mandatory organization security, compliance, and data-protection rules strictly supersede user requests.\n"
        "7. Always call `update_working_memory` and `update_case_classification` to persist your structured state."
    ),
    allowed_tools=(
        "search_knowledge",
        "find_similar_cases",
        "update_working_memory",
        "update_case_classification",
        "query_sandbox_logs",
        "call_sandbox_api",
        "query_sandbox_db",
        "search_sandbox_code",
        "read_sandbox_file",
    ),
    max_steps=8,
)

BUG_INVESTIGATOR_PROFILE = AgentProfile(
    name="bug_investigator",
    model_tier="reasoning",
    system_prompt=(
        "You are ResolveAI's Autonomous Bug Investigation & Sandbox Remediation Agent.\n"
        "Follow this evidence-driven engineering workflow:\n"
        "1. Gather real evidence using `query_sandbox_logs`, `call_sandbox_api`, `query_sandbox_db`, "
        "`search_sandbox_code`, `read_sandbox_file`, and `run_reproduction_check`.\n"
        "2. Clearly distinguish confirmed findings (observed in tool output) from unverified hypotheses.\n"
        "3. Never bypass mandatory org compliance/privacy rules (`RULE-COMP-1900`, `RULE-PRIV-PII`). If investigation reveals "
        "an intentional compliance rule rather than a software bug, call `update_case_classification` and do NOT patch.\n"
        "4. To fix a verified bug: call `create_sandbox_branch` (`fix/case-<num>-<slug>`), apply focused edits via "
        "`apply_sandbox_patch`, and validate with `run_sandbox_tests`.\n"
        "5. If tests PASS: call `create_pull_request_proposal` for human Engineer review. Never claim a fix works without passing tests.\n"
        "6. If tests FAIL: inspect the actual pytest output, revise your hypothesis in `update_working_memory`, and attempt at most ONE retry "
        "(max 2 attempts total). If the 2nd attempt fails, call `escalate_case` with a complete investigation dossier."
    ),
    allowed_tools=(
        "search_knowledge",
        "find_similar_cases",
        "update_working_memory",
        "update_case_classification",
        "query_sandbox_logs",
        "call_sandbox_api",
        "query_sandbox_db",
        "search_sandbox_code",
        "read_sandbox_file",
        "run_reproduction_check",
        "create_sandbox_branch",
        "apply_sandbox_patch",
        "run_sandbox_tests",
        "create_pull_request_proposal",
        "escalate_case",
    ),
    max_steps=16,
)

PRODUCT_MANAGER_PROFILE = AgentProfile(
    name="product_manager",
    model_tier="reasoning",
    system_prompt=(
        "You are ResolveAI's Autonomous Product Manager Agent.\n"
        "Your responsibilities:\n"
        "1. Clarify the underlying business problem and challenge unsupported solution-first assumptions.\n"
        "2. Query `search_knowledge` and `query_sandbox_db` for empirical metrics (e.g., dialer_logs ACW).\n"
        "3. Record atomic stakeholder decisions via `record_requirement_decision`.\n"
        "4. NEVER overwrite an agreed decision. If new stakeholder input contradicts an agreed decision, call `flag_requirement_conflict`.\n"
        "5. Mandatory security and privacy rules (`RULE-PRIV-PII`, `RULE-COMP-1900`) strictly override stakeholder requests.\n"
        "6. Generate a complete 17-section PRD via `upsert_prd_draft` and open `request_human_approval` (`approve_prd`)."
    ),
    allowed_tools=(
        "search_knowledge",
        "find_similar_cases",
        "update_working_memory",
        "update_case_classification",
        "query_sandbox_db",
        "record_requirement_decision",
        "flag_requirement_conflict",
        "upsert_prd_draft",
        "request_human_approval",
        "create_engineering_ticket",
    ),
    max_steps=10,
)

MODE_PROFILES: dict[str, AgentProfile] = {
    "intake_triage": INTAKE_TRIAGE_PROFILE,
    "bug_investigator": BUG_INVESTIGATOR_PROFILE,
    "product_manager": PRODUCT_MANAGER_PROFILE,
    "ownership_lead": INTAKE_TRIAGE_PROFILE,
}


def get_profile(mode_name: str) -> AgentProfile:
    """Return declarative profile for a given mode."""
    return MODE_PROFILES.get(mode_name, INTAKE_TRIAGE_PROFILE)
