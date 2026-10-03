# 02_ARCHITECTURE.md: System Architecture

**Pattern:** Hybrid Monorepo (The "Winning Architecture")[cite: 8].

## Core Components
1. **Database Layer (Django):** Manages the PostgreSQL (NeonDB) connection, models, and migrations (`core_db`). Provides the Admin Panel[cite: 8].
2. **Agent / API Layer (FastAPI):** Exposes asynchronous endpoints (`/api/run_crew`). Initializes Django via `django.setup()` to allow CrewAI direct synchronous access to the Django ORM[cite: 9].
3. **AI Logic (CrewAI + Gemini):** Three agents orchestrating tasks via `hackathon_core/agents/crew.py` and `hackathon_core/agents/tools.py`.
4. **Frontend (Streamlit):** A mission-control dashboard polling the FastAPI backend and database to visualize telemetry and agent decisions[cite: 11].
5. **Simulator (`core_db` management command):** `python hackathon_core/manage.py simulate`
   generates deterministic telemetry for the active home fleet and writes only through
   `services.telemetry.ingest_reading`. `dev_runner.py` runs this same command; there
   is no second simulator.

Telemetry CSV ownership was removed in Step 6. The dashboard and simulator use the
database only; `live_sensor_stream.csv` is not generated or read by either. Restarting
the simulator continues from the current clock and appends new readings only: it does
not backfill historical rows or deduplicate existing rows.