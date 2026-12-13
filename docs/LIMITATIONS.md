# ResolveAI — Known Limitations & Scope Boundaries

1. **Replay Mode vs. Live LLM Execution**:
   - In the current test/demo environment without `OPENAI_API_KEY` or `GEMINI_API_KEY`, `LLMClient` operates in deterministic **Replay Mode** (`replay-deterministic-v1`). All orchestration steps, tool calls, SQL queries, Git branches, patches, and `pytest` runs are real, but LLM reasoning is replayed deterministically and live token cost is `0.0` (marked unavailable in evaluation metrics).
2. **Simulated Internal Notifications**:
   - Follow-up reminders and ownership assignments create in-app `Notification` records labeled `[Simulated Internal ...]` rather than sending external emails, Slack messages, or WhatsApp messages.
3. **Local Git Sandbox vs. External GitHub**:
   - Bug investigation creates local `fix/case-*` Git branches and internal `PrProposal` records inside `sandbox_app/`. No external GitHub PRs or production deployments are performed.
4. **Local Process Sandbox Isolation**:
   - `sandbox_app/` is isolated via path canonicalisation, symlink checks, `?mode=ro` SQLite, `shell=False` allowlists, and timeouts, rather than OS-level containers/VMs.
5. **SQLite FTS5 Retrieval (No Vector DB)**:
   - Knowledge retrieval uses SQLite FTS5 + BM25 + metadata filtering as specified for the 24-hour implementation; semantic vector embeddings are intentionally not included.
6. **In-Memory Token Revocation**:
   - Logged-out `jti` entries are stored in an in-memory set (`_REVOKED_JTIS`) for the 24-hour scope rather than a distributed Redis store.
7. **Continuous Learning Without Auto-Retraining**:
   - Human feedback (`FeedbackEvent`) creates `human_correction` knowledge items for future retrieval; it does not fine-tune or retrain LLM weights.
