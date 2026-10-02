"""FastAPI bridge for the synchronous Django/CrewAI workflow."""
import os
import sys
from pathlib import Path
from typing import Any, Optional

from fastapi import BackgroundTasks, FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
CORE = Path(__file__).resolve().parent
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
if str(ROOT) not in sys.path:
    sys.path.insert(1, str(ROOT))
for ambiguous_path in ("", str(ROOT)):
    while ambiguous_path in sys.path:
        sys.path.remove(ambiguous_path)
if "agents" in sys.modules and not hasattr(sys.modules["agents"], "__path__"):
    del sys.modules["agents"]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.settings")
import django

django.setup()

from core_db.models import AgentLog, SensorReading  # noqa: E402
from agents.crew import run_crew_sync  # noqa: E402

app = FastAPI(title="PraxisGuard API", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


class CrewRequest(BaseModel):
    machine_id: str = "VENT-ICU-01"


def _log_payload(row: AgentLog) -> dict[str, Any]:
    return {"id": row.pk, "timestamp": row.timestamp.isoformat(), "machine_id": row.machine_id,
            "agent_name": row.agent_name, "action_type": row.action_type, "status": row.status,
            "risk_score": row.risk_score, "recommendation": row.recommendation, "details": row.details}


@app.get("/")
def root() -> dict[str, str]:
    return {"status": "online", "service": "PraxisGuard API"}


@app.post("/api/run_crew")
def run_crew(request: CrewRequest, background_tasks: BackgroundTasks) -> dict[str, str]:
    machine_id = request.machine_id.strip()
    if not machine_id:
        return {"status": "rejected", "error": "machine_id is required"}
    background_tasks.add_task(run_crew_sync, machine_id)
    return {"status": "started", "machine_id": machine_id}


@app.get("/api/logs")
def logs(limit: int = Query(default=50, ge=1, le=200), machine_id: Optional[str] = None) -> list[dict[str, Any]]:
    query = AgentLog.objects.all()
    if machine_id:
        query = query.filter(machine_id=machine_id)
    return [_log_payload(row) for row in query.order_by("-timestamp")[:limit]]


@app.get("/api/telemetry/{machine_id}")
def telemetry(machine_id: str, limit: int = Query(default=100, ge=1, le=2000)) -> list[dict[str, Any]]:
    rows = list(SensorReading.objects.filter(machine_id=machine_id).order_by("-timestamp")[:limit])
    return [{"machine_id": row.machine_id, "machine_model": row.machine_model, "ward_id": row.ward_id,
             "vibration_mm_s": row.vibration_mm_s, "temperature_c": row.temperature_c,
             "pressure_kpa": row.pressure_kpa, "error_code": row.error_code,
             "timestamp": row.timestamp.isoformat()} for row in reversed(rows)]


@app.get("/api/agent-logs")
def agent_logs(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    return logs(limit=limit)
