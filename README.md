# PraxisGuard

**Predictive medical equipment maintenance and crisis response for hospital operations**

PraxisGuard is a hybrid Django, FastAPI, and Streamlit application that detects likely medical-equipment failures, coordinates maintenance logistics, and prepares hospital contingency actions. It combines deterministic telemetry analysis with an extensible multi-agent workflow, direct Django ORM access, and role-based operational controls.

## Why PraxisGuard

Reactive maintenance can leave clinicians without life-critical equipment when it is needed most. PraxisGuard turns live sensor readings into an actionable maintenance workflow:

- predicts equipment failure risk within 72 hours
- identifies spare parts and certified technician availability
- reserves backup equipment through an affiliated-hospital network
- creates maintenance tickets and tracks proposed actions
- records agent decisions and state changes for auditability

## Key capabilities

- **Live telemetry ingestion** for vibration, temperature, pressure, and device error codes
- **72-hour probability-of-failure assessment** with normal, warning, critical, and emergency classifications
- **Three-agent workflow**: sensor assessment, logistics coordination, and contingency planning
- **Deterministic demo mode** for repeatable judging and offline demonstrations
- **Hospital network registry** with active, certified, and mutually exclusive backup equipment
- **Parts and technician management** with inventory, orders, bookings, and maintenance tickets
- **Human approval flow** for proposed state-changing actions
- **Role-based API authentication** for viewers, operators, and approvers
- **Mission-control dashboard** built with Streamlit and Plotly
- **Append-only audit trail** for agent activity and operational decisions

## Architecture

```text
Streamlit Dashboard
        |
        | REST / browser polling
        v
FastAPI API  <----  Uvicorn
        |
        | Django ORM
        v
Django core_db models ---- SQLite (local) / PostgreSQL (production)
        |
        v
CrewAI facade + deterministic orchestration
        |
        v
Sensor / Logistics / Contingency agent tools
```

The repository uses a hybrid monorepo:

| Area | Technology |
|---|---|
| Data and migrations | Django 5.2, Django ORM |
| Database | SQLite for local fallback, PostgreSQL in production |
| API | FastAPI, Uvicorn, Pydantic |
| Agent workflow | Synchronous Python orchestration; optional CrewAI and Gemini integration |
| Dashboard | Streamlit, Plotly, Pydeck |
| Demo tooling | Deterministic Django management commands |

FastAPI executes Django ORM work through the thread pool and uses FastAPI background tasks for agent runs. Agent tools access Django models directly instead of calling the application's own HTTP API.

## Quick start

### Prerequisites

- Python 3.11 or later
- PostgreSQL, if not using the local SQLite fallback
- A virtual environment

### 1. Clone and install

```bash
git clone https://github.com/AtharvaShaha/PraxisGuard.git
cd PraxisGuard

python -m venv .venv
source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Use `requirements_min.txt` for the dashboard/API stack without optional CrewAI packages.

### 2. Configure the environment

Copy `.env.example` to `.env` and adjust the values:

```bash
cp .env.example .env
```

For a local SQLite demo, the minimum useful settings are:

```env
DJANGO_DEBUG=true
DJANGO_SECRET_KEY=replace-with-a-long-random-value
ALLOWED_HOSTS=localhost,127.0.0.1
PRAXIS_AUTH_DISABLED=true
PRAXIS_DEMO_MODE=true
PRAXIS_INGEST_KEY=local-demo-ingest-key
```

`PRAXIS_AUTH_DISABLED=true` is restricted to debug mode and is intended only for local development. Remove it or set it to `false` before production use.

### 3. Initialize the database

```bash
python manage.py migrate
python manage.py seed_praxis_data --reset
python manage.py create_demo_users
```

To use PostgreSQL or Neon, set `DATABASE_URL` to a valid PostgreSQL connection string. The database falls back to `hackathon_core/db.sqlite3` when `DATABASE_URL` is absent.

### 4. Run the demo

```bash
python dev_runner.py
```

This launches:

- the deterministic simulator
- the FastAPI API at `http://127.0.0.1:8000`
- the Streamlit dashboard at `http://localhost:8501`

Interactive API documentation is available at:

- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

On Windows, `start_dev.ps1` is also available as a virtual-environment wrapper.

## Run services individually

```bash
# Django migrations and administration
python manage.py migrate
python manage.py createsuperuser

# API
python -m uvicorn hackathon_core.run_api:app --reload --host 0.0.0.0 --port 8000

# Dashboard
python -m streamlit run dashboard.py

# Deterministic telemetry simulation
python manage.py simulate --machines all --interval 5 --duration 60 --seed 42
```

The simulator writes only to the active home-fleet registry and remains the telemetry source of truth. It does not backfill historical readings or generate telemetry CSV files when restarted.

## Demo workflow

1. Seed the hospital network, equipment, parts, technician slots, and baseline telemetry.
2. Start the API, dashboard, and simulator.
3. Select `VENT-ICU-01` in the mission-control dashboard.
4. Trigger an assessment or start the simulator with a critical scenario.
5. Review the 72-hour failure probability and agent decisions.
6. Inspect proposed actions and maintenance tickets.
7. Approve or reject state-changing actions through a role-authorized workflow.

Useful reset and validation commands:

```bash
python manage.py seed_praxis_data --reset
python manage.py backfill_machines
python manage.py verify_machine_refs
python manage.py cleanup_simulated_readings 30
```

## API overview

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/auth/login` | Authenticate a demo user and issue a bearer token |
| `GET` | `/api/health` | Basic application health |
| `GET` | `/api/ready` | Database readiness check |
| `GET` | `/api/machines` | List registered equipment |
| `POST` | `/api/ingest/reading` | Ingest a sensor reading |
| `POST` | `/api/machines/{machine_id}/assess` | Start an assessment run |
| `GET` | `/api/runs/{run_id}` | Get run status and results |
| `GET` | `/api/runs/{run_id}/events` | Get agent run events |
| `POST` | `/api/actions` | Create a proposed action |
| `POST` | `/api/actions/{action_id}/approve` | Approve a proposed action |
| `POST` | `/api/actions/{action_id}/reject` | Reject a proposed action |
| `GET` | `/api/tickets` | List maintenance tickets |
| `POST` | `/api/tickets` | Create a maintenance ticket |
| `POST` | `/api/tickets/{ticket_id}/transition` | Change ticket lifecycle status |
| `GET` | `/api/logs` | Read append-only agent audit logs |

Sensor ingest requires `X-Ingest-Key: $PRAXIS_INGEST_KEY`. Operational API routes use role-based bearer authentication unless `PRAXIS_AUTH_DISABLED=true` is set for local debug mode.

## Authentication

The demo seed creates three Django role users:

| User | Role | Access |
|---|---|---|
| `demo_viewer` | Viewer | Read-only API and dashboard data |
| `demo_operator` | Operator | Viewer access plus operational actions |
| `demo_approver` | Approver | Operator access plus approval/rejection actions |

Passwords can be supplied with `PRAXIS_VIEWER_PASSWORD`, `PRAXIS_OPERATOR_PASSWORD`, and `PRAXIS_APPROVER_PASSWORD`. If omitted, `create_demo_users` prints generated passwords once.

## Agent workflow

### Sensor Agent

Analyzes the recent telemetry window and calculates a 72-hour probability of failure. It evaluates vibration, temperature, pressure, and error-code signals.

### Logistics Agent

Checks spare-part inventory, opens replacement orders when stock is below the reorder threshold, and schedules a certified technician.

### Contingency Agent

Searches the affiliated network for active, certified backup equipment outside the home hospital, reserves eligible units, and exposes the charge-nurse alert path.

The default orchestration is deterministic and repeatable. CrewAI and Gemini packages are optional; a run requesting LLM mode fails explicitly if `GEMINI_API_KEY` is missing instead of silently changing behavior.

## Testing

```bash
python manage.py test
python -m unittest tests.test_layout
```

The test suite covers registry maintenance, migrations, telemetry validation, machine pagination, ticket lifecycle rules, agent-log immutability, concurrent runs, approval and rejection behavior, and compatibility shims.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | None | PostgreSQL/Neon connection string; omitted for SQLite fallback |
| `DJANGO_SECRET_KEY` | Required outside debug | Django signing key |
| `DJANGO_DEBUG` | `false` | Enables debug-only behavior |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Django allowed hosts |
| `PRAXIS_CORS_ORIGINS` | Empty | Comma-separated HTTPS origins |
| `PRAXIS_AUTH_DISABLED` | `false` | Disables API auth only in debug mode |
| `PRAXIS_AUTH_SECRET` | Django secret | Signing key for bearer tokens |
| `PRAXIS_AUTH_TOKEN_TTL_SECONDS` | `900` | Bearer-token lifetime |
| `PRAXIS_INGEST_KEY` | Empty | Shared key for device-reading ingest |
| `GEMINI_API_KEY` | Empty | Optional Gemini provider key |
| `GEMINI_MODEL` | `gemini-1.5-flash` | Optional CrewAI model |
| `N8N_WEBHOOK_URL` | Empty | Optional nurse-alert webhook |
| `PRAXIS_HOME_HOSPITAL_ID` | `MH-HOME` | Protected home-hospital registry node |
| `STALE_AFTER_SECONDS` | `30` | Telemetry staleness threshold |
| `PRAXIS_THRESHOLDS` | Built-in JSON | Sensor-risk thresholds |
| `PRAXIS_RUN_TIMEOUT_S` | `120` | Agent-run timeout |

See [`.env.example`](.env.example) for the complete environment template.

## Documentation

- [Product requirements](docs/01_PRD.md)
- [Architecture](docs/02_ARCHITECTURE.md)
- [Database model](docs/03_DATABASE.md)
- [API specification](docs/04_API_SPEC.md)
- [AI agents](docs/05_AI_AGENTS.md)
- [Development rules](docs/06_RULES.md)
- [Design system](docs/07_DESIGN_SYSTEM.md)
- [Implementation phases](docs/08_PHASES.md)
- [Testing](docs/09_TESTING.md)
- [Deployment](docs/10_DEPLOYMENT.md)

## Project status

PraxisGuard is an operational hackathon prototype with a deterministic demo path and production-oriented database, authentication, and audit abstractions. It is not a medical device and must not be used as the sole basis for clinical decisions.
