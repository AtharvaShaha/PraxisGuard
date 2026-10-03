"""FastAPI bridge for the synchronous Django/CrewAI workflow."""
import os
import sys
from pathlib import Path
from typing import Any, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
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
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.hackathon_core.settings")
import django

django.setup()
from django.conf import settings  # noqa: E402

from core_db.models import (  # noqa: E402
    AgentLog,
    HospitalNetworkNode,
    MaintenanceTicket,
    NetworkEquipment,
    PartOrder,
    SensorReading,
    SparePartInventory,
    TechnicianSchedule,
)
from core_db.services import audit, maintenance, network, registry, telemetry as telemetry_service  # noqa: E402
from core_db.services.errors import NotFound  # noqa: E402
from hackathon_core.agents.crew import run_crew_sync  # noqa: E402

app = FastAPI(title="PraxisGuard API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.PRAXIS_CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CrewRequest(BaseModel):
    machine_id: str = "VENT-ICU-01"


def _log_payload(row: AgentLog) -> dict[str, Any]:
    return {"id": row.pk, "timestamp": row.timestamp.isoformat(), "machine_id": row.machine_id,
            "agent_name": row.agent_name, "action_type": row.action_type, "status": row.status,
            "risk_score": row.risk_score, "recommendation": row.recommendation, "details": row.details}


def _machine_payload(machine: NetworkEquipment) -> dict[str, Any]:
    latest = SensorReading.objects.filter(machine_id=machine.machine_id).order_by("-timestamp").first()
    latest_log = AgentLog.objects.filter(machine_id=machine.machine_id, action_type="POF_ASSESSMENT").first()
    return {
        "machine_id": machine.machine_id,
        "machine_type": machine.machine_type,
        "model_name": machine.model_name,
        "status": machine.status,
        "is_certified": machine.is_certified,
        "hospital": {"hospital_id": machine.node.hospital_id, "name": machine.node.name, "city": machine.node.city},
        "ward_id": latest.ward_id if latest else "",
        "latest_reading": {
            "vibration_mm_s": latest.vibration_mm_s,
            "temperature_c": latest.temperature_c,
            "pressure_kpa": latest.pressure_kpa,
            "error_code": latest.error_code,
            "timestamp": latest.timestamp.isoformat(),
        } if latest else None,
        "risk_score": latest_log.risk_score if latest_log else None,
        "risk_status": latest_log.status if latest_log else "PENDING",
    }


def _run_and_record(machine_id: str, start_log_id: int) -> None:
    try:
        result = run_crew_sync(machine_id)
        if not result.get("ok"):
            AgentLog.objects.filter(pk=start_log_id).update(
                status="FAILED", recommendation="Assessment failed", details=result
            )
            return
        AgentLog.objects.filter(pk=start_log_id).update(
            status="COMPLETED", recommendation="Assessment workflow completed", details=result
        )
    except Exception as exc:  # noqa: BLE001
        AgentLog.objects.filter(pk=start_log_id).update(
            status="FAILED", recommendation="Assessment workflow failed",
            details={"error": f"{type(exc).__name__}: {exc}"},
        )


@app.get("/")
def root() -> dict[str, str]:
    return {"status": "online", "service": "PraxisGuard API"}


@app.get("/api/machines")
def machines(machine_type: Optional[str] = None, status: Optional[str] = None) -> list[dict[str, Any]]:
    return registry.list_machines(category=machine_type or "", status=status or "")["results"]


@app.get("/api/machines/{machine_id}")
def machine(machine_id: str) -> dict[str, Any]:
    try:
        return registry.get_machine(machine_id)
    except NotFound:
        raise HTTPException(status_code=404, detail=f"Unknown machine '{machine_id}'")


@app.get("/api/network")
def network() -> list[dict[str, Any]]:
    return network.topology()


@app.get("/api/maintenance")
def maintenance(machine_id: Optional[str] = None, limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
    return [{"ticket_id": ticket.ticket_id, "machine_id": ticket.machine_id, "severity": ticket.severity,
             "pof": ticket.pof, "status": ticket.status, "ward_id": ticket.ward_id,
             "notes": ticket.notes, "created_at": ticket.created_at.isoformat(),
             "technician": ticket.technician_slot.technician_name if ticket.technician_slot else None,
             "part_order": ticket.part_order.order_id if ticket.part_order else None}
            for ticket in maintenance.list_tickets(machine_id or "", limit)]


@app.post("/api/run_crew")
def run_crew(request: CrewRequest, background_tasks: BackgroundTasks) -> dict[str, str]:
    machine_id = request.machine_id.strip()
    if not machine_id:
        raise HTTPException(status_code=400, detail="machine_id is required")
    if not NetworkEquipment.objects.filter(machine_id=machine_id).exists():
        raise HTTPException(status_code=404, detail=f"Unknown machine '{machine_id}'")
    start_log = AgentLog.objects.create(
        agent_name="SYSTEM", action_type="ASSESSMENT_RUN", machine_id=machine_id,
        status="STARTED", risk_score=0.0, recommendation="Assessment workflow started",
        details={"workflow": "sensor -> logistics -> contingency"},
    )
    background_tasks.add_task(_run_and_record, machine_id, start_log.pk)
    return {"status": "started", "machine_id": machine_id, "run_id": str(start_log.pk)}


@app.get("/api/logs")
def logs(limit: int = Query(default=50, ge=1, le=200), machine_id: Optional[str] = None) -> list[dict[str, Any]]:
    return [_log_payload(row) for row in audit.list_agent_logs(limit, machine_id)]


@app.get("/api/telemetry/{machine_id}")
def telemetry(machine_id: str, limit: int = Query(default=100, ge=1, le=2000)) -> list[dict[str, Any]]:
    rows = telemetry_service.get_readings(machine_id, limit=limit)
    return [{"machine_id": row.machine_id, "machine_model": row.machine_model, "ward_id": row.ward_id,
             "vibration_mm_s": row.vibration_mm_s, "temperature_c": row.temperature_c,
             "pressure_kpa": row.pressure_kpa, "error_code": row.error_code,
             "timestamp": row.timestamp.isoformat()} for row in reversed(rows)]


@app.get("/api/agent-logs")
def agent_logs(limit: int = Query(default=50, ge=1, le=200)) -> list[dict[str, Any]]:
    return logs(limit=limit)
