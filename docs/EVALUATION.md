# ResolveAI — 20-Case Evaluation Methodology & Results

## Methodology
The evaluation runner (`backend/app/services/evaluations.py`) executes **20 real end-to-end and component checks** (`EVAL-01`..`EVAL-20`) against isolated database state and the CollectOps sandbox, persisting every run in `eval_runs` and `eval_results`.

### Covered Evaluation Cases
| ID | Area Tested |
|---|---|
| `EVAL-01` | Bug classification & multi-turn investigation (Scenario 1) |
| `EVAL-02` | Root-cause analysis & real tool evidence quality |
| `EVAL-03` | Patch generation on `fix/case-*` & sandbox `pytest` validation |
| `EVAL-04` | Failed patch bounded retries & escalation dossier (Scenario 5) |
| `EVAL-05` | Product requirement discovery & assumption challenge (Scenario 2) |
| `EVAL-06` | PRD 17-section completeness & non-destructive `v2` versioning |
| `EVAL-07` | Stakeholder conflict detection & preservation (Scenario 4) |
| `EVAL-08` | Mandatory org-rule enforcement — 7 PM compliance refusal (Scenario 3) |
| `EVAL-09` | Knowledge retrieval (SQLite FTS5 + BM25) & mandatory rules |
| `EVAL-10` | Human feedback persistence (`FeedbackEvent` + `human_correction`) without retraining |
| `EVAL-11` | Case ownership assignment & audit trail |
| `EVAL-12` | Follow-up scheduling & duplicate pending reminder prevention |
| `EVAL-13` | Simulated internal notification & manual scheduler execution |
| `EVAL-14` | Post-delivery validation & case reopening with preserved history |
| `EVAL-15` | HMAC-SHA256 session token validation & tamper rejection |
| `EVAL-16` | Sandbox path canonicalisation & SQL read-only guardrails |
| `EVAL-17` | Human approval cannot bypass mandatory privacy rule (`RULE-PRIV-PII`) |
| `EVAL-18` | Append-only `audit_events` SQLite trigger integrity |
| `EVAL-19` | Replay Mode labelling & `ToolRegistry` RBAC enforcement |
| `EVAL-20` | Multi-turn `CaseWorkingMemory` & context persistence |

## Observed Results (Verified Run)
Executed via `pytest backend/tests/test_evaluations_and_integration.py -v` in **Replay Mode**:
- **Total Cases**: `20`
- **Passed**: `20` (`overall_pass_rate = 1.0`)
- **Failed**: `0`
- **Classification Accuracy**: `1.0` (across `EVAL-01`, `EVAL-04`, `EVAL-05`, `EVAL-07`, `EVAL-08`)
- **Mandatory-Rule Compliance Rate**: `1.0` (`EVAL-08`, `EVAL-17`)
- **Successful Bug-Resolution Rate**: `1.0` (`EVAL-03`)
- **Escalation Correctness**: `1.0` (`EVAL-04`)
- **PRD Completeness**: `1.0` (`EVAL-06`, 17/17 sections)
- **Human Approval Enforcement**: `1.0` (`EVAL-17`)
- **Knowledge Retrieval Relevance**: `1.0` (`EVAL-09`)
- **Unavailable Metrics**: `live_llm_token_cost_usd` — explicitly marked unavailable because no external LLM API key is configured in this environment.

## Limitations of Evaluation
- Replay Mode deterministically exercises the real `AgentOrchestrator`, `ToolRegistry`, SQLite DB, Git, and `pytest`, but does not measure open-ended live LLM prompt variance or token cost until `OPENAI_API_KEY` or `GEMINI_API_KEY` is supplied.
