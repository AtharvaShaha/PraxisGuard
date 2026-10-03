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
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.settings")
import django

django.setup()
from django.conf import settings  # noqa: E402

from core_db.models import (  # noqa: E402
    AgentLog,
    AgentRun,
    HospitalNetworkNode,
    MaintenanceTicket,
    NetworkEquipment,
    PartOrder,
    SensorReading,
    SparePartInventory,
    TechnicianSchedule,
)
from core_db.services import audit, maintenance, network, registry, telemetry as telemetry_service  # noqa: E402
from core_db.services.errors import Conflict, NotFound, ValidationFailed  # noqa: E402
from core_db.services.tickets import create_ticket, get_ticket, ticket_payload, transition_ticket  # noqa: E402
from core_db.services.runs import create_run  # noqa: E402
from agents.crew import execute_agent_run  # noqa: E402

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
    mode: str = "deterministic"


class TicketCreateRequest(BaseModel):
    machine_id: str
    actor: str = "operator"
    reason: str = ""
    severity: str = "WARNING"
    pof: float = 0.0


class TicketTransitionRequest(BaseModel):
    status: str
    actor: str = "operator"
    reason: str = ""
    operator_note: str = ""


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
    return [ticket_payload(ticket) for ticket in maintenance.list_tickets(machine_id or "", limit)]


@app.post("/api/maintenance", status_code=201)
def create_maintenance_ticket(request: TicketCreateRequest) -> dict[str, Any]:
    try:
        ticket = create_ticket(
            request.machine_id, actor=request.actor, reason=request.reason,
            severity=request.severity, pof=request.pof,
        )
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (Conflict, ValidationFailed) as exc:
        raise HTTPException(status_code=409 if isinstance(exc, Conflict) else 422, detail=str(exc))
    return {"ok": True, "data": ticket_payload(ticket)}


@app.get("/api/maintenance/{ticket_id}")
def maintenance_ticket(ticket_id: str) -> dict[str, Any]:
    try:
        return {"ok": True, "data": ticket_payload(get_ticket(ticket_id))}
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/maintenance/{ticket_id}/transition")
def transition_maintenance_ticket(ticket_id: str, request: TicketTransitionRequest) -> dict[str, Any]:
    try:
        ticket = transition_ticket(
            ticket_id, request.status, actor=request.actor, reason=request.reason,
            operator_note=request.operator_note,
        )
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Conflict as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValidationFailed as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"ok": True, "data": ticket_payload(ticket)}


@app.post("/api/run_crew")
def run_crew(request: CrewRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    machine_id = request.machine_id.strip()
    if not machine_id:
        raise HTTPException(status_code=400, detail="machine_id is required")
    try:
        run = create_run(machine_id, request.mode)
    except Conflict as exc:
        if exc.active_run_id:
            existing = AgentRun.objects.get(run_id=exc.active_run_id)
            return {"ok": True, "data": _run_payload(existing), "meta": {"existing": True}}
        raise HTTPException(status_code=409, detail=str(exc))
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    background_tasks.add_task(execute_agent_run, str(run.run_id))
    return {"ok": True, "data": _run_payload(run), "meta": {"existing": False}}


def _run_payload(run: AgentRun) -> dict[str, Any]:
    return {"run_id": str(run.run_id), "machine_id": run.machine_id, "status": run.status,
            "mode": run.mode, "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "error_code": run.error_code, "error_message": run.error_message, "result": run.result}


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str) -> dict[str, Any]:
    try:
        run = AgentRun.objects.get(run_id=run_id)
    except (AgentRun.DoesNotExist, ValueError):
        raise HTTPException(status_code=404, detail="Unknown run")
    return {"ok": True, "data": _run_payload(run), "steps": [
        {"sequence": step.sequence, "agent_name": step.agent_name, "task": step.task,
         "tool_name": step.tool_name, "status": step.status, "started_at": step.started_at.isoformat(),
         "finished_at": step.finished_at.isoformat() if step.finished_at else None,
         "input_summary": step.input_summary, "output_summary": step.output_summary, "error": step.error}
        for step in run.steps.all()
    ]}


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
