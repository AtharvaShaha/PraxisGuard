# PraxisGuard project rules (apply to every task)

## Stack (verify against the repo; never assume)
Django ORM (core_db, hackathon_core) on PostgreSQL/NeonDB with SQLite fallback.
FastAPI (run_api.py, :8000) calls django.setup() and uses the ORM directly.
Streamlit dashboard. dev_runner.py starts simulator + API + dashboard.
CrewAI + Google Gemini. Optional n8n webhook (N8N_WEBHOOK_URL).
Dev machine is Windows: give PowerShell commands only.

## Truthfulness (highest priority)
- Never say something works unless you ran it in this session and saw the output.
- Every final report must have: Changed files / Commands run + real result / Verified / NOT verified / Known risks.
- Mock integrations (supplier, courier, hospital network, sterilization, patient scheduling) must be labelled "SIMULATED" in API responses and UI. Never present them as real transactions.
- Heuristic risk scores must be labelled "heuristic estimate", never "ML model".
- No fabricated data in UI or API. Empty data -> explicit empty state.

## Change discipline
- Do ONLY the current step. Note out-of-scope problems in docs/BACKLOG.md; do not fix them.
- Reuse existing code. No duplicate models, endpoints, agents, dashboards, or tool implementations.
- Migrations are additive only (new nullable/defaulted fields, new tables). No destructive migration, reset, or data deletion without showing the effect first and asking.
- Seeds and workflows must be idempotent: running twice creates no duplicates.
- Never commit secrets. Read config from environment. Keep .env.example current.
- AgentLog is append-only.

## Architecture layering
UI (Streamlit) -> api_client -> FastAPI routers/schemas -> services -> Django ORM.
Agent tools and the approval executor call the SAME service functions (single implementation of each action).
Mock external APIs live only in mock_services.py.

## API conventions
Success: {"ok": true, "data": ..., "meta": {...}}. Error: {"ok": false, "error": {"code": "...", "message": "..."}}.
Status codes: 200, 201, 202 (async started), 400/422 (validation), 404 (unknown machine/id), 409 (conflict/duplicate/invalid transition), 503 (DB/dependency down).
Validate machine_id (pattern + existence). Sync ORM code must not run on the event loop.

## Quality bar
Type hints, small modules, docstrings on public functions, tests for new logic (pytest/pytest-django or Django TestCase).
Log with the logging module. Never log secrets.

## Canonical layout (from docs/AUDIT.md)
Agents live ONLY in hackathon_core/agents/. API lives ONLY in hackathon_core/run_api.py. Do not create parallel copies.
Compatibility shims, if any, only re-export and carry a deprecation comment.

## Registry
NetworkEquipment is the single machine registry. Home fleet = equipment whose node.is_home is true.
Backup candidates = equipment at non-home nodes. Never reserve or dispatch a home-fleet machine as a backup.

## Consequential actions
State-changing domain functions require an ApprovalContext (an APPROVED ProposedAction). Agent tools may only propose.
Roles: viewer (read), operator (run assessments, propose, manage tickets), approver (approve/reject actions).

## Secrets
Never read, print, or commit values from .env. Refer to variables by name only.