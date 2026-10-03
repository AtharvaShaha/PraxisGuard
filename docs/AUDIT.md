# PraxisGuard Repository Audit

**Audit date:** 2026-10-03  
**Scope:** Read-only repository inspection plus the requested Django checks and bounded component smoke starts.  
**Database selected by settings:** Local SQLite at `hackathon_core/db.sqlite3`; `DATABASE_URL` was not set in the process environment.

## 1. Component inventory

| Component | Files | Status | Evidence |
|---|---|---|---|
| Django project and settings | `hackathon_core/manage.py`, `hackathon_core/hackathon_core/settings.py`, `asgi.py`, `wsgi.py` | WORKING | `python manage.py check` returned `System check identified no issues (0 silenced).`; `showmigrations` completed with all listed migrations applied. |
| Django ORM/domain app | `hackathon_core/core_db/models.py`, `admin.py`, `apps.py`, migrations `0001`-`0004` | WORKING | `makemigrations --check --dry-run` returned `No changes detected`; all eight domain tables exist in the configured DB. |
| FastAPI service | `hackathon_core/run_api.py`, root `api.py` compatibility import | PARTIAL | Existing `127.0.0.1:8000/` returned HTTP 200 `{"status":"online","service":"PraxisGuard API"}`. A clean alternate-port start on `18000` reached Uvicorn startup and returned the same HTTP 200. Default-port smoke reported bind error `10048` because the port was already occupied. |
| API contract | `hackathon_core/run_api.py` | PARTIAL | OpenAPI listed `/`, machines, network, maintenance, run, logs, and telemetry routes. Responses are plain arrays/status objects rather than the documented `{"ok":true,"data":...,"meta":...}` envelope; no health-specific `/health` route is present. |
| Streamlit dashboard | `dashboard.py` | WORKING | Existing `/_stcore/health` returned HTTP 200 `ok`; clean alternate-port start on `18501` printed the Streamlit URLs and health returned HTTP 200 `ok`. Default port `8501` was already occupied. |
| Sensor simulator | `simulate_live_server.py`, `live_sensor_stream.csv`, `hackathon_core/live_sensor_stream.csv` | PARTIAL | Fifteen-second smoke produced five high-value readings and printed `Saved to CSV + DB`. It is hard-coded to `VENT-ICU-01`, so it is not a multi-machine simulator. The smoke appended to the root tracked CSV and was restored after the test. |
| Dev orchestration | `dev_runner.py`, `start_dev.ps1` | PARTIAL | The runner starts simulator, Uvicorn, and Streamlit, but uses `--reload`, fixed ports, broad exception swallowing in output/shutdown handling, and no readiness checks. The requested components were therefore tested individually rather than through the runner. |
| Agent orchestration | `hackathon_core/agents/crew.py`, root `agents.py` shim | PARTIAL | Deterministic synchronous workflow is present and imports successfully through the API. CrewAI is optional and facade construction falls back to deterministic orchestration. No persisted run/step state exists beyond log rows. |
| Agent tools | `hackathon_core/agents/tools.py` | PARTIAL | Sensor, logistics, contingency, logging, and safe error-boundary tools exist. Consequential tools directly mutate ORM state; there is no operator approval gate. |
| External integrations | `hackathon_core/agents/mock_services.py` and `tools.py` | WORKING (SIMULATED) | Supplier, hospital network, courier, sterilization, and patient scheduling are deterministic mock functions. The n8n alert path has an explicit dry-run fallback when `N8N_WEBHOOK_URL` is empty. |
| Seed/data setup | `hackathon_core/core_db/management/commands/seed_praxis_data.py` | WORKING | Idempotent `update_or_create`/`get_or_create` seed logic is present; no seed command was run during this audit to avoid changing data. |
| Tests | `hackathon_core/core_db/tests.py` | MISSING | The file contains only the generated `TestCase` placeholder; no substantive automated coverage was found. |
| Documentation | `README.md`, `docs/01_PRD.md`-`docs/10_DEPLOYMENT.md` | PARTIAL | The phase/design documents describe the intended hybrid architecture, but the README is only a title and several docs still contain citation placeholders and do not describe the current API envelope or approval/run requirements. |
| Configuration/secrets hygiene | `.env`, `requirements.txt`, `.gitignore`, settings | CONFLICTING | `.env` is tracked and contains populated credential-shaped values; settings load both nested and repository-root `.env` files. `DEBUG` defaults to true, `ALLOWED_HOSTS` is `["*"]`, and CORS allows every origin. Values are intentionally not reproduced in this audit. |

## 2. Data model inventory and configured DB state

The configured connection was confirmed as `django.db.backends.sqlite3`, with database tables introspected from `hackathon_core/db.sqlite3`. Every domain table below exists.

| Model / table | Fields (including Django primary key) | Exists | Rows observed |
|---|---|---:|---:|
| `SensorReading` / `core_db_sensorreading` | `id`, `machine_id`, `machine_model`, `ward_id`, `vibration_mm_s`, `temperature_c`, `pressure_kpa`, `error_code`, `timestamp` | Yes | 667 |
| `AgentLog` / `core_db_agentlog` | `id`, `machine_id`, `status`, `risk_score`, `recommendation`, `timestamp`, `agent_name`, `action_type`, `details` | Yes | 56 |
| `HospitalNetworkNode` / `core_db_hospitalnetworknode` | `id`, `hospital_id`, `name`, `city`, `latitude`, `longitude`, `is_home`, `is_affiliated`, `api_status`, `contact_phone` | Yes | 6 |
| `NetworkEquipment` / `core_db_networkequipment` | `id`, `node`, `machine_id`, `machine_type`, `model_name`, `status`, `is_certified`, `last_sterilized_at`, `reserved_for`, `reserved_at` | Yes | 8 |
| `SparePartInventory` / `core_db_sparepartinventory` | `id`, `part_sku`, `part_name`, `machine_model`, `quantity_on_hand`, `reorder_threshold`, `unit_cost`, `preferred_supplier_id`, `warehouse_location` | Yes | 4 |
| `PartOrder` / `core_db_partorder` | `id`, `order_id`, `part_sku`, `supplier_id`, `machine_id`, `quantity`, `unit_cost`, `status`, `eta`, `created_at` | Yes | 2 |
| `TechnicianSchedule` / `core_db_technicianschedule` | `id`, `technician_id`, `technician_name`, `certifications`, `slot_start`, `slot_end`, `is_booked`, `booked_for_machine`, `urgency`, `booked_at` | Yes | 48 |
| `MaintenanceTicket` / `core_db_maintenanceticket` | `id`, `ticket_id`, `machine_id`, `severity`, `pof`, `status`, `ward_id`, `bed_id`, `technician_slot`, `part_order`, `patient_window_start`, `patient_window_end`, `notes`, `created_at`, `updated_at` | Yes | 1 |

Supporting Django tables also present: the standard admin, auth, content-types, migration, and session tables. Migration state showed all `core_db` migrations `0001_initial` through `0004_...` applied.

The model has machine type and hospital/ward data indirectly (`NetworkEquipment.machine_type`, foreign-key `node`, and `SensorReading.ward_id`), but there is no dedicated machine registry model and no database constraint tying telemetry `machine_id` to equipment. `MaintenanceTicket.machine_id` is also a free-form string.

## 3. Conflicts and duplicates

* **Two API entrypoints:** `api.py` is a deprecated compatibility shim re-exporting `hackathon_core.run_api.app`; the real app is `hackathon_core/run_api.py`.
* **Two agent entrypoints:** root `agents.py` is a deprecated compatibility shim re-exporting the package implementation in `hackathon_core/agents/`; the actual crew/tools implementation is package-owned.
* **Two telemetry CSV locations:** root `live_sensor_stream.csv` is used by the simulator/settings, while `hackathon_core/live_sensor_stream.csv` is also tracked. Their ownership is not documented and can produce divergent data.
* **Resolved stale references:** `end_to_end.py` now calls `/api/run_crew` with a machine payload, `check_db.py` uses `vibration_mm_s` and `temperature_c`, and `docs/04_API_SPEC.md` documents the current run response. The common success/error envelope remains a later API-contract step.
* **No duplicate dashboard implementation found:** only root `dashboard.py` is an application dashboard. The architecture docs describe one dashboard.
* **No duplicate Django URL configuration found:** `hackathon_core/hackathon_core/urls.py` only exposes admin; FastAPI owns the application routes.

## 4. Gap analysis against product requirements

| Requirement | Evidence | Assessment |
|---|---|---|
| Machine registry with category/hospital/ward | `NetworkEquipment.machine_type`, `node`, and telemetry `ward_id`; `/api/machines` and `/api/network` expose them | **Partial.** Registry is implicit and ward is not a machine field or relational constraint. |
| Multi-machine simulator | Simulator writes one hard-coded `VENT-ICU-01`; seed contains eight machines | **Missing.** Seed has multiple machines, but live simulation does not iterate/configure them. |
| Run tracking with per-step progress | `/api/run_crew` creates one `AgentLog` start row and later updates it; crew writes decision logs | **Partial.** No run model, step IDs, sequence, timestamps, progress endpoint, or durable state machine. |
| Operator approval before consequential actions | Tools order parts, book technicians, reserve equipment, dispatch, sterilize, and alert directly | **Missing.** No approval model, API, UI approval action, or enforcement gate. |
| Ticket lifecycle with server-side validation | `MaintenanceTicket.Status` choices exist; tools create/update tickets | **Partial.** No API for create/update/transition, no transition rules, and `machine_id` is not validated against the registry in ticket operations. |
| Hospital coordinates | `HospitalNetworkNode.latitude` and `longitude`; network endpoint and map use them | **Working.** Coordinates are seeded and used by distance calculations/UI. |
| Auth/CORS | Django auth middleware is installed; FastAPI has wildcard CORS and no authentication dependency | **Missing for API security.** Browser auth is not wired to FastAPI; wildcard CORS is unsafe beyond local demo use. |
| Health endpoint | `/` returns an online status; no `/health` route or dependency/database health detail | **Partial.** Root smoke works, but the expected explicit health endpoint is absent. |

Additional product risk: PoF is a deterministic heuristic calculation and should be labelled **heuristic estimate**, not an ML model. External supplier/courier/hospital/sterilization/patient scheduling actions are **SIMULATED** in code, but API/UI payloads do not consistently carry a `SIMULATED` marker.

## 5. Environment variables

| Variable | Found in | Required? | Audit note |
|---|---|---:|---|
| `DATABASE_URL` | `.env`, settings | Optional locally; required for configured PostgreSQL deployment | Empty/unset in the audit process, so SQLite fallback was selected. A populated value in `.env` is loaded if present. |
| `SECRET_KEY` | `.env`, settings | Required for secure deployment; fallback exists | A credential-shaped value is present in the tracked `.env`; rotate/remove from version control before deployment. |
| `DEBUG` | `.env`, settings | Optional | Defaults to `True`; must be false in deployment. |
| `GEMINI_API_KEY` | `.env`/CrewAI dependency convention | Optional for deterministic fallback; required for real Gemini use | `.env` contains a populated credential-shaped value; not reproduced here. |
| `GOOGLE_API_KEY` | `.env`/CrewAI dependency convention | Optional for deterministic fallback; required by some Google integrations | The runtime reported both Google and Gemini keys set and selected `GOOGLE_API_KEY`. |
| `GEMINI_MODEL` | `hackathon_core/agents/crew.py` | Optional | Defaults to `gemini-1.5-flash`. |
| `N8N_WEBHOOK_URL` | `.env`, `tools.py` | Optional | Empty means `ALERT_DRY_RUN`; non-empty causes an outbound webhook call. |
| `MAPBOX_API_KEY` | `dashboard.py` | Optional | Empty uses Carto dark map style. |
| `DJANGO_SETTINGS_MODULE` | entrypoints | Optional for normal scripts | Entrypoints default it to `hackathon_core.settings`. |

There is no `.env.example` in the tracked tree. `docs/10_DEPLOYMENT.md` documents only a subset of the variables and does not warn that `.env` is tracked.

## 6. Recommended ordered plan adapted to Steps 2-14

1. **Step 2 — establish one supported layout:** choose the package-owned `hackathon_core/agents` and `hackathon_core/run_api.py` as canonical; retain thin compatibility shims only if required, and remove stale endpoint/helper references from samples.
2. **Step 3 — configuration and secrets:** remove credential material from tracked `.env`, add a safe `.env.example`, set production-safe defaults, and document all variables above.
3. **Step 4 — registry/data constraints:** introduce a dedicated machine registry or make `NetworkEquipment` the explicit registry with category, hospital, and ward; add nullable/defaulted additive fields and indexes, then add migration tests.
4. **Step 5 — simulator:** replace the hard-coded simulator with an idempotent multi-machine generator, make CSV ownership unambiguous, and ensure every generated reading references a registered machine.
5. **Step 6 — service layer:** extract shared validated domain operations from tools/API so the same functions are used by agents and approval execution; keep external integrations in `mock_services.py`.
6. **Step 7 — run tracking:** add a run and per-step model with statuses, sequence, start/end timestamps, error details, and an API to retrieve progress. Preserve append-only `AgentLog`.
7. **Step 8 — approval gate:** add approval requests and an operator action in the dashboard/API. Make every consequential tool return a pending approval rather than mutate state until approved; enforce this server-side.
8. **Step 9 — ticket lifecycle:** add create/read/transition endpoints with a server-side transition matrix, machine existence validation, conflict handling, and audit rows.
9. **Step 10 — API contract:** standardize success/error envelopes, add `/health` with database/dependency status, validate machine IDs consistently, and move ORM work off the event loop where needed.
10. **Step 11 — auth/CORS:** add authentication/authorization for operators and approvers, replace wildcard CORS with configured origins, and add negative tests for unauthorized consequential actions.
11. **Step 12 — UI truthfulness:** show explicit empty states, `SIMULATED` labels for all mock actions, and “heuristic estimate” for PoF; add run-step progress and approval controls.
12. **Step 13 — tests:** add model/migration, API contract, transition, approval, concurrency, simulator, tool, and smoke tests; update `docs/09_TESTING.md` with exact commands.
13. **Step 14 — deployment hardening:** verify PostgreSQL/Neon configuration, health/readiness, process supervision, secrets rotation, logging, and a clean no-secrets checkout before release.

### Risks

* Changing the current SQLite fallback or existing seeded data can affect the hackathon demo; migrations should remain additive and be rehearsed against a copy first.
* Adding approval gates changes current autonomous workflow behavior and requires a deliberate operator UX/state model.
* Existing background runs can create duplicate orders/logs unless run IDs and idempotency keys are introduced.
* Wildcard CORS and tracked secrets are immediate deployment risks even though the local demo starts.
* The simulator writes live data while the dashboard reads the same DB, so concurrent smoke/demo runs can contaminate evidence unless isolated.
* CrewAI/Gemini availability is optional and runtime behavior differs between deterministic fallback and real LLM execution.

## Verified / NOT verified

### Verified

* `python manage.py check` — passed: `System check identified no issues (0 silenced).`
* `python manage.py makemigrations --check --dry-run` — passed: `No changes detected`.
* `python manage.py showmigrations` — completed; all displayed migrations, including `core_db` `0001`-`0004`, were marked `[X]`.
* Actual configured DB engine, table existence, model fields, and row counts were queried through Django ORM/introspection.
* Existing API root and dashboard health responded with HTTP 200.
* Clean alternate-port smoke starts for API (`18000`) and dashboard (`18501`) completed and responded.
* Simulator ran for approximately 15 seconds and wrote five readings before being stopped; its generated CSV change was restored.
* The final working tree was clean after restoring the smoke-generated CSV change.

### NOT verified

* PostgreSQL/NeonDB connectivity or production migration execution; the audit used SQLite because `DATABASE_URL` was unset.
* Real Gemini/CrewAI execution, n8n delivery, supplier, courier, hospital, sterilization, and patient-scheduling integrations; these remain simulated or optional.
* Full end-to-end approval, ticket transition, multi-machine, auth, CORS, and run-progress behavior; corresponding implementation surfaces are absent or incomplete.
* Meaningful automated tests; the repository contains no substantive test cases.
* Default-port startup in isolation: ports 8000 and 8501 were already occupied, producing Windows bind/availability errors, although the existing services answered and alternate-port starts succeeded.
