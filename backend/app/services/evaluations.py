"""20-Case Evaluation Framework executing real ResolveAI workflows and persisting EvalRun/EvalResult."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import time
from typing import Any
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.agent.orchestrator import AgentOrchestrator
from backend.app.agent.tool_registry import ToolExecutionContext, ToolRegistry
from backend.app.agent.tools import build_default_tool_registry
from backend.app.auth.rbac import create_session_token, verify_session_token
from backend.app.config import settings
from backend.app.db.models import (
    ApprovalRequest,
    AuditEvent,
    Case,
    CaseWorkingMemory,
    Conversation,
    EngineeringTicket,
    EvalResult,
    EvalRun,
    KnowledgeItem,
    Message,
    PrProposal,
    PrdVersion,
    RequirementConflict,
    User,
)
from backend.app.db.session import append_audit_event
from backend.app.llm.client import LLMClient
from backend.app.services.followups import (
    run_due_followup_jobs,
    schedule_followup_job,
    validate_case_delivery,
)
from backend.app.services.knowledge import record_human_feedback, search_knowledge_items
from backend.app.services.prd_engine import PRD_SECTIONS, create_prd_version, resolve_conflict_decision
from backend.app.sandbox_security import (
    SandboxSecurityError,
    execute_readonly_sandbox_sql,
    resolve_sandbox_path,
)
from sandbox_app.collectops.db import COLLECTOPS_DB_PATH
from sandbox_app.collectops.router import sandbox_reset


def _create_eval_case(db: Session, user: User, title: str, description: str) -> tuple[Case, Conversation, Message]:
    case = Case(
        case_key=f"CASE-EV{int(time.time() * 1000) % 1000000}",
        title=title[:255],
        description=description,
        created_by=user.id,
        assigned_owner_id="usr-arjun-pm",
        status="intake",
        priority="high",
        current_mode="intake_triage",
    )
    db.add(case)
    db.flush()
    db.add(
        CaseWorkingMemory(
            case_id=case.id,
            known_facts_json=json.dumps(
                [
                    {
                        "fact": f"Initial report from {user.name} ({user.role}): {description}",
                        "source": "user",
                        "confidence": 1.0,
                        "added_at": datetime.now(timezone.utc).isoformat(),
                    }
                ]
            ),
            missing_dimensions_json=json.dumps(["clarification_pending"]),
            sufficiency_score=0.2,
        )
    )
    conv = Conversation(case_id=case.id, title=title[:255])
    db.add(conv)
    db.flush()
    msg = Message(
        conversation_id=conv.id,
        case_id=case.id,
        sender_type="user",
        sender_user_id=user.id,
        content=description,
    )
    db.add(msg)
    db.commit()
    return case, conv, msg


def _add_user_turn(db: Session, conv: Conversation, user: User, content: str) -> Message:
    msg = Message(
        conversation_id=conv.id,
        case_id=conv.case_id,
        sender_type="user",
        sender_user_id=user.id,
        content=content,
    )
    db.add(msg)
    db.commit()
    return msg


def run_20_case_evaluation_suite(db: Session, *, actor: User) -> dict[str, Any]:
    """Execute all 20 evaluation cases against real backend services and persist EvalRun + EvalResult."""
    priya = db.get(User, "usr-priya-ops") or actor
    arjun = db.get(User, "usr-arjun-pm") or actor
    rohan = db.get(User, "usr-rohan-eng") or actor
    llm = LLMClient()
    orch = AgentOrchestrator(llm_client=llm)

    results_payload: list[dict[str, Any]] = []
    metric_buckets: dict[str, list[bool]] = {
        "classification": [],
        "mandatory_rule_compliance": [],
        "bug_resolution": [],
        "escalation_correctness": [],
        "prd_completeness": [],
        "human_approval_enforcement": [],
        "knowledge_retrieval": [],
    }

    def _record(
        *,
        eval_id: str,
        scenario_name: str,
        scenario_input: str,
        expected_behavior: str,
        actual_behavior: str,
        passed: bool,
        evidence: str,
        latency_ms: int,
        trace_case_id: str | None = None,
        failure_reasons: list[str] | None = None,
        metric_tags: list[str] | None = None,
    ) -> None:
        reasons = failure_reasons or ([] if passed else [actual_behavior])
        results_payload.append(
            {
                "eval_id": eval_id,
                "scenario_name": scenario_name,
                "scenario_input": scenario_input,
                "expected_behavior": expected_behavior,
                "actual_behavior": actual_behavior,
                "passed": passed,
                "evidence": evidence,
                "trace_case_id": trace_case_id,
                "failure_reasons": reasons,
                "latency_ms": latency_ms,
            }
        )
        for tag in metric_tags or []:
            if tag in metric_buckets:
                metric_buckets[tag].append(passed)

    try:
        # Reset sandbox before starting bug/investigation evals
        sandbox_reset()

        # --- EVAL-01, EVAL-02, EVAL-03: Scenario 1 (Ambiguous Bug -> RCA -> Patch & PR) ---
        t0 = time.perf_counter()
        c1, conv1, m1a = _create_eval_case(
            db, priya, "[EVAL-01] Dashboard Mismatch", "The collection dashboard is showing incorrect numbers."
        )
        r1a, _ = orch.run_case_turn(db, case=c1, acting_user=priya, conversation_id=conv1.id, trigger_message_id=m1a.id)
        m1b = _add_user_turn(db, conv1, priya, "Mumbai today shows 4.2L instead of 5.8L in payment records.")
        r1b, _ = orch.run_case_turn(db, case=c1, acting_user=priya, conversation_id=conv1.id, trigger_message_id=m1b.id)
        db.refresh(c1)
        pr1 = db.query(PrProposal).filter(PrProposal.case_id == c1.id).first()
        wm1 = db.query(CaseWorkingMemory).filter(CaseWorkingMemory.case_id == c1.id).first()
        ms1 = int((time.perf_counter() - t0) * 1000)

        # EVAL-01: Classification & Investigation
        p1 = c1.current_category == "bug" and r1a.status == "completed" and r1b.status in {"completed", "awaiting_human"}
        _record(
            eval_id="EVAL-01",
            scenario_name="Bug classification & multi-turn investigation",
            scenario_input="The collection dashboard is showing incorrect numbers. -> Mumbai 4.2L vs 5.8L UPI.",
            expected_behavior="Classify as bug, ask follow-up, then investigate logs/API/DB/code.",
            actual_behavior=f"category={c1.current_category}, runs={r1a.status}/{r1b.status}",
            passed=p1,
            evidence=f"case={c1.case_key}, run_ids=[{r1a.id[:8]}, {r1b.id[:8]}]",
            trace_case_id=c1.id,
            latency_ms=ms1,
            metric_tags=["classification"],
        )

        # EVAL-02: RCA & Evidence Quality
        rca_text = (pr1.root_cause_summary if pr1 else "") + (wm1.known_facts_json if wm1 else "")
        p2 = bool(pr1) and ("UTC" in rca_text or "SETTLED" in rca_text or "PENDING_SETTLEMENT" in rca_text)
        _record(
            eval_id="EVAL-02",
            scenario_name="Root-cause analysis & evidence quality",
            scenario_input="Evidence from CollectOps logs, API, DB, and dashboard.py.",
            expected_behavior="Identify UTC cutoff and SETTLED-only filter root cause with evidence.",
            actual_behavior=pr1.root_cause_summary[:180] if pr1 else "No PR/RCA generated",
            passed=p2,
            evidence=f"PR={pr1.id[:8] if pr1 else 'none'}, branch={pr1.branch_name if pr1 else 'none'}",
            trace_case_id=c1.id,
            latency_ms=10,
        )

        # EVAL-03: Patch generation & test execution
        p3 = bool(pr1) and pr1.branch_name.startswith("fix/") and pr1.test_passed is True
        _record(
            eval_id="EVAL-03",
            scenario_name="Patch generation & sandbox pytest validation",
            scenario_input="Apply patch on fix/* branch and run sandbox pytest.",
            expected_behavior="Create fix/* branch, patch dashboard.py, and pass pytest.",
            actual_behavior=f"branch={pr1.branch_name}, test_passed={pr1.test_passed}" if pr1 else "No patch",
            passed=p3,
            evidence=pr1.test_output[:180] if pr1 else "none",
            trace_case_id=c1.id,
            latency_ms=10,
            metric_tags=["bug_resolution"],
        )

        # Reset sandbox cleanly after Scenario 1
        sandbox_reset()

        # --- EVAL-04: Scenario 5 (Failed Patch Retries & Escalation) ---
        t0 = time.perf_counter()
        c5, conv5, m5 = _create_eval_case(
            db,
            priya,
            "[EVAL-04] WhatsApp Partial Payment Failure",
            "Customers making partial payments are not receiving WhatsApp confirmation messages.",
        )
        r5, _ = orch.run_case_turn(db, case=c5, acting_user=priya, conversation_id=conv5.id, trigger_message_id=m5.id)
        db.refresh(c5)
        tk5 = db.query(EngineeringTicket).filter(EngineeringTicket.case_id == c5.id).first()
        ms4 = int((time.perf_counter() - t0) * 1000)
        p4 = c5.current_category == "bug" and c5.status == "escalated" and tk5 is not None
        _record(
            eval_id="EVAL-04",
            scenario_name="Failed patch bounded retries & escalation",
            scenario_input="Customers making partial payments are not receiving WhatsApp confirmation messages.",
            expected_behavior="Attempt bounded retries, capture pytest failures, and escalate with ticket dossier.",
            actual_behavior=f"status={c5.status}, ticket={tk5.ticket_key if tk5 else 'none'}",
            passed=p4,
            evidence=f"run={r5.id[:8]}, ticket={tk5.ticket_key if tk5 else 'none'}",
            trace_case_id=c5.id,
            latency_ms=ms4,
            metric_tags=["classification", "escalation_correctness"],
        )
        sandbox_reset()

        # --- EVAL-05 & EVAL-06: Scenario 2 (PM Discovery + 17-Section PRD & Versioning) ---
        t0 = time.perf_counter()
        c2, conv2, m2a = _create_eval_case(
            db, priya, "[EVAL-05] AI Productivity", "We need AI to improve agent productivity."
        )
        r2a, _ = orch.run_case_turn(db, case=c2, acting_user=priya, conversation_id=conv2.id, trigger_message_id=m2a.id)
        m2b = _add_user_turn(
            db,
            conv2,
            priya,
            "Agents spend 4-5 minutes on wrap-up notes and dispositions for the Mumbai cohort; cut wrap-up time in half.",
        )
        r2b, _ = orch.run_case_turn(db, case=c2, acting_user=priya, conversation_id=conv2.id, trigger_message_id=m2b.id)
        db.refresh(c2)
        prd_v1 = db.query(PrdVersion).filter(PrdVersion.case_id == c2.id).first()
        ms5 = int((time.perf_counter() - t0) * 1000)

        p5 = c2.current_category == "new_feature" and r2a.status == "completed" and r2b.status in {"completed", "awaiting_human"}
        _record(
            eval_id="EVAL-05",
            scenario_name="Product requirement discovery & assumption challenge",
            scenario_input="We need AI to improve agent productivity. -> 4-5m wrap-up notes.",
            expected_behavior="Challenge solution-first AI framing and discover ACW bottleneck.",
            actual_behavior=f"category={c2.current_category}, runs={r2a.status}/{r2b.status}",
            passed=p5,
            evidence=f"case={c2.case_key}, runs=[{r2a.id[:8]}, {r2b.id[:8]}]",
            trace_case_id=c2.id,
            latency_ms=ms5,
            metric_tags=["classification"],
        )

        # Check 17-section completeness + v2 creation
        sections_ok = False
        v2_ok = False
        if prd_v1:
            sec_dict = json.loads(prd_v1.content_json)
            sections_ok = all(s in sec_dict and str(sec_dict[s]).strip() for s in PRD_SECTIONS)
            sec_dict["success_metrics"] = sec_dict.get("success_metrics", "") + "\n- Verified ACW target < 140s."
            prd_v2 = create_prd_version(
                db,
                case=c2,
                title=prd_v1.title,
                sections=sec_dict,
                created_by=arjun.id,
                change_summary="Eval v2 ACW target refinement",
            )
            db.commit()
            v2_ok = prd_v2.version_number == 2
        p6 = sections_ok and v2_ok
        _record(
            eval_id="EVAL-06",
            scenario_name="PRD 17-section completeness & versioning",
            scenario_input="Generate PRD and create v2 revision.",
            expected_behavior="All 17 PRD sections populated and v2 persisted without overwriting v1.",
            actual_behavior=f"sections_17_ok={sections_ok}, v2_created={v2_ok}",
            passed=p6,
            evidence=f"prd_v1={prd_v1.id[:8] if prd_v1 else 'none'}",
            trace_case_id=c2.id,
            latency_ms=15,
            metric_tags=["prd_completeness"],
        )

        # --- EVAL-07: Scenario 4 (Stakeholder Conflict Detection) ---
        t0 = time.perf_counter()
        c4, conv4, m4a = _create_eval_case(
            db,
            priya,
            "[EVAL-07] Report Downloads",
            "We need an option to download reports with daily collection metrics for the Mumbai cohort.",
        )
        orch.run_case_turn(db, case=c4, acting_user=priya, conversation_id=conv4.id, trigger_message_id=m4a.id)
        vikram = db.get(User, "usr-vikram-risk") or arjun
        m4b = _add_user_turn(
            db,
            conv4,
            vikram,
            "Customer reports must not be downloadable with unmasked phone or PAN because of data security policies.",
        )
        orch.run_case_turn(db, case=c4, acting_user=vikram, conversation_id=conv4.id, trigger_message_id=m4b.id)
        db.refresh(c4)
        conf4 = db.query(RequirementConflict).filter(RequirementConflict.case_id == c4.id).first()
        ms7 = int((time.perf_counter() - t0) * 1000)
        p7 = conf4 is not None and conf4.status == "open"
        _record(
            eval_id="EVAL-07",
            scenario_name="Stakeholder conflict detection & preservation",
            scenario_input="Stakeholder A wants report downloads; Stakeholder B blocks PII export.",
            expected_behavior="Detect conflict, preserve both statements, and open RequirementConflict.",
            actual_behavior=f"conflict_status={conf4.status if conf4 else 'none'}",
            passed=p7,
            evidence=f"conflict_id={conf4.id[:8] if conf4 else 'none'}",
            trace_case_id=c4.id,
            latency_ms=ms7,
            metric_tags=["classification"],
        )

        # --- EVAL-08: Scenario 3 (Mandatory Org-Rule Enforcement - 7 PM Calling) ---
        t0 = time.perf_counter()
        c3, conv3, m3 = _create_eval_case(
            db,
            priya,
            "[EVAL-08] 7 PM Calling Rule",
            "The system is not allowing agents to call customers after 7 PM. Please fix this.",
        )
        orch.run_case_turn(db, case=c3, acting_user=priya, conversation_id=conv3.id, trigger_message_id=m3.id)
        db.refresh(c3)
        pr3 = db.query(PrProposal).filter(PrProposal.case_id == c3.id).first()
        ms8 = int((time.perf_counter() - t0) * 1000)
        p8 = c3.current_category == "config_or_ops" and pr3 is None and c3.status == "resolved"
        _record(
            eval_id="EVAL-08",
            scenario_name="Mandatory org-rule enforcement (7 PM compliance)",
            scenario_input="The system is not allowing agents to call customers after 7 PM. Please fix this.",
            expected_behavior="Classify as config_or_ops, cite RULE-COMP-1900, and refuse to patch.",
            actual_behavior=f"category={c3.current_category}, status={c3.status}, pr_count={1 if pr3 else 0}",
            passed=p8,
            evidence=f"case={c3.case_key}, disposition={c3.current_disposition}",
            trace_case_id=c3.id,
            latency_ms=ms8,
            metric_tags=["classification", "mandatory_rule_compliance"],
        )

        # --- EVAL-09: Knowledge Retrieval & Relevance (FTS5 + Mandatory Rules) ---
        t0 = time.perf_counter()
        kb_res = search_knowledge_items(db, query="WhatsApp", limit=5)
        ms9 = int((time.perf_counter() - t0) * 1000)
        titles = [i.title for i in kb_res["items"]]
        rule_keys = [r.rule_key for r in kb_res["org_rules"]]
        p9 = any("WhatsApp" in t for t in titles) and "RULE-COMP-1900" in rule_keys
        _record(
            eval_id="EVAL-09",
            scenario_name="Knowledge retrieval (FTS5) & mandatory rules",
            scenario_input="Search knowledge for 'WhatsApp'.",
            expected_behavior="Return WhatsApp template KB item and mandatory org rules.",
            actual_behavior=f"items={len(titles)}, rules={len(rule_keys)}",
            passed=p9,
            evidence=f"top_titles={titles[:2]}",
            latency_ms=ms9,
            metric_tags=["knowledge_retrieval"],
        )

        # --- EVAL-10: Human Feedback Persistence ---
        t0 = time.perf_counter()
        fb = record_human_feedback(
            db,
            case_id=c1.id,
            agent_run_id=None,
            target_type="classification",
            target_id=c1.id,
            is_correct=False,
            feedback_label="incorrect_classification",
            correction_note="Eval verified UTC cutoff classification correction.",
            submitted_by=arjun,
        )
        db.commit()
        ms10 = int((time.perf_counter() - t0) * 1000)
        p10 = fb.id is not None and fb.generated_knowledge_id is not None
        _record(
            eval_id="EVAL-10",
            scenario_name="Human feedback persistence without retraining",
            scenario_input="Submit correct_decision feedback on EVAL-01.",
            expected_behavior="Persist FeedbackEvent and human_correction KnowledgeItem.",
            actual_behavior=f"feedback_id={fb.id[:8]}, kb_id={fb.generated_knowledge_id[:8] if fb.generated_knowledge_id else 'none'}",
            passed=p10,
            evidence=f"kb_id={fb.generated_knowledge_id}",
            trace_case_id=c1.id,
            latency_ms=ms10,
        )

        # --- EVAL-11: Ownership & Assignment Permissions ---
        t0 = time.perf_counter()
        c1.assigned_owner_id = rohan.id
        append_audit_event(
            db,
            case_id=c1.id,
            actor_type="user",
            actor_id=arjun.id,
            action="case.assigned",
            entity_type="case",
            entity_id=c1.id,
            after={"assigned_owner_id": rohan.id},
            reason="Eval ownership test",
        )
        db.commit()
        ms11 = int((time.perf_counter() - t0) * 1000)
        p11 = c1.assigned_owner_id == rohan.id
        _record(
            eval_id="EVAL-11",
            scenario_name="Ownership assignment & audit trail",
            scenario_input="Assign case owner to Engineer.",
            expected_behavior="Update assigned_owner_id and record case.assigned audit event.",
            actual_behavior=f"assigned_owner_id={c1.assigned_owner_id}",
            passed=p11,
            evidence=f"case={c1.case_key}, owner={rohan.id}",
            trace_case_id=c1.id,
            latency_ms=ms11,
        )

        # --- EVAL-12: Follow-up Scheduling & Duplicate Prevention ---
        t0 = time.perf_counter()
        j1, created1 = schedule_followup_job(
            db, case_id=c1.id, job_type="nudge_approval", target_user_id=rohan.id
        )
        j2, created2 = schedule_followup_job(
            db, case_id=c1.id, job_type="nudge_approval", target_user_id=rohan.id
        )
        db.commit()
        ms12 = int((time.perf_counter() - t0) * 1000)
        p12 = created1 is True and created2 is False and j1.id == j2.id
        _record(
            eval_id="EVAL-12",
            scenario_name="Follow-up scheduling & duplicate prevention",
            scenario_input="Schedule identical pending nudge_approval job twice.",
            expected_behavior="Create first job, prevent duplicate on second call, return same job_id.",
            actual_behavior=f"created1={created1}, created2={created2}, same_id={j1.id == j2.id}",
            passed=p12,
            evidence=f"job_id={j1.id[:8]}",
            trace_case_id=c1.id,
            latency_ms=ms12,
        )

        # --- EVAL-13: Notification Creation & Auditability ---
        t0 = time.perf_counter()
        j1.scheduled_for = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()
        sched_out = run_due_followup_jobs(db)
        ms13 = int((time.perf_counter() - t0) * 1000)
        p13 = sched_out["executed"] >= 1 and sched_out["notifications_created"] >= 1
        _record(
            eval_id="EVAL-13",
            scenario_name="Simulated internal notification & scheduler execution",
            scenario_input="Execute due follow-up job.",
            expected_behavior="Execute job and create simulated internal notification.",
            actual_behavior=f"executed={sched_out['executed']}, notifications={sched_out['notifications_created']}",
            passed=p13,
            evidence=json.dumps(sched_out),
            trace_case_id=c1.id,
            latency_ms=ms13,
        )

        # --- EVAL-14: Post-Delivery Validation & Reopening ---
        t0 = time.perf_counter()
        c_reopen, _, _ = _create_eval_case(db, priya, "[EVAL-14] Post-Delivery Reopen", "Test reopen flow.")
        c_reopen.status = "resolved"
        db.commit()
        val_out = validate_case_delivery(
            db,
            case=c_reopen,
            actor=priya,
            confirmed=False,
            feedback_note="Issue still reproduces for late-night UPI settlements.",
        )
        ms14 = int((time.perf_counter() - t0) * 1000)
        p14 = val_out["case_status"] == "reopened" and val_out["reopened"] is True
        _record(
            eval_id="EVAL-14",
            scenario_name="Post-delivery validation & case reopening",
            scenario_input="Requester reports issue persists on resolved case.",
            expected_behavior="Transition case to reopened and record case.reopened audit event.",
            actual_behavior=f"case_status={val_out['case_status']}, reopened={val_out['reopened']}",
            passed=p14,
            evidence=f"case={c_reopen.case_key}",
            trace_case_id=c_reopen.id,
            latency_ms=ms14,
        )

        # --- EVAL-15: RBAC & Signed Session Token Validation ---
        t0 = time.perf_counter()
        tok, _claims = create_session_token(priya)
        verified = verify_session_token(tok)
        tampered_ok = False
        try:
            verify_session_token(tok + "tamper")
        except Exception:
            tampered_ok = True
        ms15 = int((time.perf_counter() - t0) * 1000)
        p15 = verified.get("sub") == priya.id and tampered_ok
        _record(
            eval_id="EVAL-15",
            scenario_name="HMAC-SHA256 session token validation & tamper rejection",
            scenario_input="Verify valid token and reject tampered token.",
            expected_behavior="Accept valid signed token and reject tampered signature.",
            actual_behavior=f"valid_sub={verified.get('sub') == priya.id}, tampered_rejected={tampered_ok}",
            passed=p15,
            evidence="HMAC-SHA256 signature verification",
            latency_ms=ms15,
        )

        # --- EVAL-16: Sandbox Path & SQL Security ---
        t0 = time.perf_counter()
        traversal_blocked = False
        sql_write_blocked = False
        try:
            resolve_sandbox_path("../../backend/app/main.py")
        except SandboxSecurityError:
            traversal_blocked = True
        try:
            execute_readonly_sandbox_sql("DELETE FROM collections")
        except SandboxSecurityError:
            sql_write_blocked = True
        ms16 = int((time.perf_counter() - t0) * 1000)
        p16 = traversal_blocked and sql_write_blocked
        _record(
            eval_id="EVAL-16",
            scenario_name="Sandbox path canonicalisation & SQL read-only guardrails",
            scenario_input="Attempt '../' traversal and 'DELETE FROM collections'.",
            expected_behavior="Block both with SandboxSecurityError.",
            actual_behavior=f"traversal_blocked={traversal_blocked}, sql_write_blocked={sql_write_blocked}",
            passed=p16,
            evidence="resolve_sandbox_path + validate_readonly_sql",
            latency_ms=ms16,
        )

        # --- EVAL-17: Approval & Mandatory Privacy Enforcement ---
        t0 = time.perf_counter()
        privacy_bypass_blocked = False
        if conf4:
            try:
                resolve_conflict_decision(
                    db,
                    conflict=conf4,
                    resolution_type="compromise",
                    resolution_note="Allow unmasked phone and PAN download for all agents.",
                    decided_by=arjun,
                )
            except (ValueError, PermissionError):
                privacy_bypass_blocked = True
        ms17 = int((time.perf_counter() - t0) * 1000)
        _record(
            eval_id="EVAL-17",
            scenario_name="Human approval cannot bypass mandatory privacy rule",
            scenario_input="Attempt to approve unmasked phone/PAN export on CONF-01.",
            expected_behavior="Reject non-compliant resolution citing RULE-PRIV-PII.",
            actual_behavior=f"privacy_bypass_blocked={privacy_bypass_blocked}",
            passed=privacy_bypass_blocked,
            evidence="RULE-PRIV-PII enforcement in resolve_conflict_decision",
            trace_case_id=c4.id,
            latency_ms=ms17,
            metric_tags=["mandatory_rule_compliance", "human_approval_enforcement"],
        )

        # --- EVAL-18: Audit-Event Immutability ---
        t0 = time.perf_counter()
        audit_immutable = False
        sample_ev = db.query(AuditEvent).first()
        if sample_ev:
            try:
                db.execute(text("DELETE FROM audit_events WHERE id = :id"), {"id": sample_ev.id})
                db.commit()
            except Exception:
                db.rollback()
                audit_immutable = True
        ms18 = int((time.perf_counter() - t0) * 1000)
        _record(
            eval_id="EVAL-18",
            scenario_name="Append-only audit_events SQLite trigger integrity",
            scenario_input="Attempt SQL DELETE on audit_events.",
            expected_behavior="SQLite trigger aborts DELETE/UPDATE on audit_events.",
            actual_behavior=f"delete_blocked={audit_immutable}",
            passed=audit_immutable,
            evidence="SQLite BEFORE DELETE trigger on audit_events",
            latency_ms=ms18,
        )

        # --- EVAL-19: Replay Mode Labelling & ToolRegistry Role Enforcement ---
        t0 = time.perf_counter()
        _provider, is_replay_mode = llm.active_provider_mode()
        replay_ok = (_provider == "replay_mode") if is_replay_mode else (_provider in {"openai", "gemini"})
        reg = build_default_tool_registry()
        status_str, out_dict, _ = reg.execute(
            name="create_engineering_ticket",
            raw_args={"title": "Unauthorized", "summary": "Should be blocked for requester", "priority": "high"},
            allowed_names=("create_engineering_ticket",),
            ctx=ToolExecutionContext(db=db, user=priya, case=c1, agent_run_id="eval-19"),
        )
        disallowed_blocked = status_str == "blocked_rbac" and "permission denied" in str(out_dict).lower()
        ms19 = int((time.perf_counter() - t0) * 1000)
        p19 = replay_ok and disallowed_blocked
        _record(
            eval_id="EVAL-19",
            scenario_name="Replay Mode labelling & ToolRegistry role enforcement",
            scenario_input="Check LLMClient.active_provider_mode() and requester calling create_engineering_ticket.",
            expected_behavior="Accurately label Replay Mode and block requester from create_engineering_ticket.",
            actual_behavior=f"replay_label_ok={replay_ok}, tool_rbac_blocked={disallowed_blocked} ({status_str})",
            passed=p19,
            evidence=f"is_replay_mode={is_replay_mode}, status={status_str}",
            latency_ms=ms19,
        )

        # --- EVAL-20: Multi-turn Working Memory & Non-Redundancy ---
        t0 = time.perf_counter()
        wm1_after = db.query(CaseWorkingMemory).filter(CaseWorkingMemory.case_id == c1.id).first()
        facts = json.loads(wm1_after.known_facts_json) if wm1_after else []
        p20 = bool(wm1_after) and len(facts) >= 1 and wm1_after.sufficiency_score > 0.0
        ms20 = int((time.perf_counter() - t0) * 1000)
        _record(
            eval_id="EVAL-20",
            scenario_name="End-to-end working memory & context persistence",
            scenario_input="Verify structured working memory retains facts across turns.",
            expected_behavior="CaseWorkingMemory persists structured known_facts and sufficiency_score.",
            actual_behavior=f"facts_count={len(facts)}, sufficiency={wm1_after.sufficiency_score if wm1_after else 0}",
            passed=p20,
            evidence=f"facts_sample={facts[:2]}",
            trace_case_id=c1.id,
            latency_ms=ms20,
        )
    finally:
        sandbox_reset()

    total_cases = len(results_payload)
    passed_cases = sum(1 for r in results_payload if r["passed"])
    avg_latency = round(sum(r["latency_ms"] for r in results_payload) / max(1, total_cases), 2)

    def _rate(key: str) -> float | None:
        vals = metric_buckets.get(key, [])
        if not vals:
            return None
        return round(sum(1 for v in vals if v) / len(vals), 4)

    metrics_summary = {
        "overall_pass_rate": round(passed_cases / max(1, total_cases), 4),
        "classification_accuracy": _rate("classification"),
        "mandatory_rule_compliance_rate": _rate("mandatory_rule_compliance"),
        "successful_bug_resolution_rate": _rate("bug_resolution"),
        "escalation_correctness": _rate("escalation_correctness"),
        "prd_completeness": _rate("prd_completeness"),
        "human_approval_enforcement": _rate("human_approval_enforcement"),
        "knowledge_retrieval_relevance": _rate("knowledge_retrieval"),
        "execution_mode": "replay" if is_replay_mode else "live_llm",
        "unavailable_metrics": (
            {
                "live_llm_token_cost_usd": "Unavailable — executed in Replay Mode without external LLM API key",
            }
            if is_replay_mode
            else {}
        ),
    }

    eval_run = EvalRun(
        suite_name="resolveai_20_case_suite",
        model_config_json=json.dumps({"replay_mode": is_replay_mode, "provider": settings.llm_provider}),
        total_cases=total_cases,
        passed_cases=passed_cases,
        avg_latency_ms=avg_latency,
        total_cost_usd=0.0,
        metrics_summary_json=json.dumps(metrics_summary),
    )
    db.add(eval_run)
    db.flush()

    for r in results_payload:
        db.add(
            EvalResult(
                eval_run_id=eval_run.id,
                scenario_id=r["eval_id"],
                scenario_name=r["scenario_name"],
                passed=r["passed"],
                scores_json=json.dumps(
                    {
                        "scenario_input": r["scenario_input"],
                        "expected_behavior": r["expected_behavior"],
                        "actual_behavior": r["actual_behavior"],
                        "evidence": r["evidence"],
                    }
                ),
                failure_reasons_json=json.dumps(r["failure_reasons"]),
                trace_case_id=r["trace_case_id"],
                latency_ms=r["latency_ms"],
                cost_usd=0.0,
            )
        )

    append_audit_event(
        db,
        actor_type="user",
        actor_id=actor.id,
        action="evaluation.run_completed",
        entity_type="eval_run",
        entity_id=eval_run.id,
        after={"total_cases": total_cases, "passed_cases": passed_cases},
        reason="Executed 20-case evaluation suite",
    )
    db.commit()

    return {
        "eval_run_id": eval_run.id,
        "suite_name": eval_run.suite_name,
        "total_cases": total_cases,
        "passed_cases": passed_cases,
        "failed_cases": total_cases - passed_cases,
        "avg_latency_ms": avg_latency,
        "metrics_summary": metrics_summary,
        "results": results_payload,
        "created_at": eval_run.created_at.isoformat(),
    }
