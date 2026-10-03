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
    query = NetworkEquipment.objects.select_related("node").order_by("machine_id")
    if machine_type:
        query = query.filter(machine_type__iexact=machine_type.strip())
    if status:
        query = query.filter(status__iexact=status.strip())
    return [_machine_payload(machine) for machine in query]


@app.get("/api/machines/{machine_id}")
def machine(machine_id: str) -> dict[str, Any]:
    record = NetworkEquipment.objects.select_related("node").filter(machine_id=machine_id.strip()).first()
    if record is None:
        raise HTTPException(status_code=404, detail=f"Unknown machine '{machine_id}'")
    return _machine_payload(record)


@app.get("/api/network")
def network() -> list[dict[str, Any]]:
    nodes = HospitalNetworkNode.objects.prefetch_related("equipment").order_by("hospital_id")
    return [{
        "hospital_id": node.hospital_id, "name": node.name, "city": node.city,
        "latitude": node.latitude, "longitude": node.longitude, "api_status": node.api_status,
        "is_home": node.is_home,
        "equipment": [{"machine_id": item.machine_id, "machine_type": item.machine_type,
                       "model_name": item.model_name, "status": item.status,
                       "is_certified": item.is_certified} for item in node.equipment.all()],
    } for node in nodes]


@app.get("/api/maintenance")
def maintenance(machine_id: Optional[str] = None, limit: int = Query(default=100, ge=1, le=500)) -> list[dict[str, Any]]:
    query = MaintenanceTicket.objects.select_related("technician_slot", "part_order")
    if machine_id:
        query = query.filter(machine_id=machine_id.strip())
    return [{"ticket_id": ticket.ticket_id, "machine_id": ticket.machine_id, "severity": ticket.severity,
             "pof": ticket.pof, "status": ticket.status, "ward_id": ticket.ward_id,
             "notes": ticket.notes, "created_at": ticket.created_at.isoformat(),
             "technician": ticket.technician_slot.technician_name if ticket.technician_slot else None,
             "part_order": ticket.part_order.order_id if ticket.part_order else None}
            for ticket in query.order_by("-created_at")[:limit]]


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
