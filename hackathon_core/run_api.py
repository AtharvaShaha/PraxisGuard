"""The single FastAPI application for the PraxisGuard API.

All endpoint functions are synchronous so Django ORM work is executed by
FastAPI's threadpool. Agent execution is queued as a background task.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Optional

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.base import BaseHTTPMiddleware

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
from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402
from django.db.migrations.executor import MigrationExecutor  # noqa: E402
from django.db.utils import OperationalError  # noqa: E402
from django.utils import timezone  # noqa: E402

from agents.crew import execute_agent_run  # noqa: E402
from core_db.models import (  # noqa: E402
    AgentLog,
    AgentRun,
    AgentRunStep,
    HospitalNetworkNode,
    MaintenanceTicket,
    NetworkEquipment,
    PartOrder,
    ProposedAction,
    SensorReading,
    SparePartInventory,
    TechnicianSchedule,
    AgentRunMode,
)
from core_db.services import audit, maintenance, network, registry, telemetry as telemetry_service  # noqa: E402
from core_db.services.approval import approve_action, reject_action  # noqa: E402
from core_db.services.errors import Conflict, DependencyUnavailable, NotFound, ValidationFailed  # noqa: E402
from core_db.services.runs import create_run  # noqa: E402
from core_db.services.tickets import create_ticket, get_ticket, ticket_payload, transition_ticket  # noqa: E402

logger = logging.getLogger("praxisguard.api")
MACHINE_PATTERN = re.compile(r"^[A-Z0-9]+(?:-[A-Z0-9]+)+$")
RANGE_WINDOWS = {"1h": timedelta(hours=1), "6h": timedelta(hours=6),
                 "24h": timedelta(hours=24), "7d": timedelta(days=7)}


def envelope(data: Any, meta: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return {"ok": True, "data": data, "meta": meta or {}}


def _error(status: int, code: str, message: str, request_id: str,
           details: Optional[dict[str, Any]] = None) -> JSONResponse:
    error = {"code": code, "message": message}
    if details:
        error.update(details)
    return JSONResponse(status_code=status, content={
        "ok": False, "error": error, "meta": {"request_id": request_id}
    })


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        request.state.request_id = request_id
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled API error request_id=%s path=%s", request_id, request.url.path)
            response = _error(500, "INTERNAL_ERROR", "An internal error occurred", request_id)
        response.headers["X-Request-ID"] = request_id
        logger.info("request_id=%s method=%s path=%s status=%s", request_id, request.method,
                    request.url.path, response.status_code)
        return response


app = FastAPI(title="PraxisGuard API", version="1.0")
app.add_middleware(RequestIdMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=settings.PRAXIS_CORS_ORIGINS,
                   allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(RequestValidationError)
def validation_error(request: Request, exc: RequestValidationError):
    return _error(422, "VALIDATION_FAILED", "Request validation failed", request.state.request_id)


@app.exception_handler(OperationalError)
def database_error(request: Request, exc: OperationalError):
    logger.error("database unavailable request_id=%s", request.state.request_id)
    return _error(503, "DEPENDENCY_UNAVAILABLE", "Database is unavailable", request.state.request_id)


@app.exception_handler(DependencyUnavailable)
def dependency_error(request: Request, exc: DependencyUnavailable):
    return _error(503, "DEPENDENCY_UNAVAILABLE", str(exc), request.state.request_id)


@app.exception_handler(NotFound)
def not_found_error(request: Request, exc: NotFound):
    return _error(404, "NOT_FOUND", str(exc), request.state.request_id)


@app.exception_handler(Conflict)
def conflict_error(request: Request, exc: Conflict):
    details = {"active_run_id": exc.active_run_id} if exc.active_run_id else None
    return _error(409, "CONFLICT", str(exc), request.state.request_id, details)


@app.exception_handler(ValidationFailed)
def service_validation_error(request: Request, exc: ValidationFailed):
    return _error(422, "VALIDATION_FAILED", str(exc), request.state.request_id)


@app.exception_handler(HTTPException)
def http_error(request: Request, exc: HTTPException):
    return _error(exc.status_code, "HTTP_ERROR", str(exc.detail), request.state.request_id)


class CrewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: str = "VENT-ICU-01"
    mode: str = "deterministic"


class ReadingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: str
    vibration_mm_s: float
    temperature_c: float
    pressure_kpa: float
    error_code: str = ""
    machine_model: str = ""
    ward_id: str = ""
    timestamp: Optional[datetime] = None
    source: str = "device"


class TicketCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    machine_id: str
    actor: str = "operator"
    reason: str = ""
    severity: str = "WARNING"
    pof: float = Field(default=0.0, ge=0, le=1)


class TicketTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str
    actor: str = "operator"
    reason: str = ""
    operator_note: str = ""


def machine_dependency(machine_id: str) -> NetworkEquipment:
    normalized = machine_id.strip().upper()
    if not MACHINE_PATTERN.fullmatch(normalized):
        raise ValidationFailed("machine_id has an invalid format")
    machine = NetworkEquipment.objects.select_related("node").filter(
        machine_id=normalized, is_active=True
    ).first()
    if machine is None:
        raise NotFound(f"Unknown machine '{machine_id}'")
    return machine


Machine = Annotated[NetworkEquipment, Depends(machine_dependency)]


def _reading_payload(row: SensorReading) -> dict[str, Any]:
    return {"id": row.pk, "machine_id": row.machine_id, "machine_model": row.machine_model,
            "ward_id": row.ward_id, "vibration_mm_s": row.vibration_mm_s,
            "temperature_c": row.temperature_c, "pressure_kpa": row.pressure_kpa,
            "error_code": row.error_code, "source": row.source, "timestamp": row.timestamp.isoformat()}


def _log_payload(row: AgentLog) -> dict[str, Any]:
    return {"id": row.pk, "timestamp": row.timestamp.isoformat(), "machine_id": row.machine_id,
            "agent_name": row.agent_name, "action_type": row.action_type, "status": row.status,
            "risk_score": row.risk_score, "recommendation": row.recommendation, "details": row.details}


def _run_payload(run: AgentRun) -> dict[str, Any]:
    return {"run_id": str(run.run_id), "machine_id": run.machine_id, "status": run.status,
            "mode": run.mode, "started_at": run.started_at.isoformat() if run.started_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None,
            "error_code": run.error_code, "error_message": run.error_message, "result": run.result}


def _action_payload(action: ProposedAction) -> dict[str, Any]:
    return {"id": action.pk, "machine_id": action.machine_id, "action_type": action.action_type,
            "params": action.params, "status": action.status, "is_simulated": action.is_simulated,
            "result": action.result, "error": action.error, "created_at": action.created_at.isoformat(),
            "expires_at": action.expires_at.isoformat()}


def _serialize_model(row: Any) -> dict[str, Any]:
    data = {field.name: getattr(row, field.name) for field in row._meta.fields}
    for key, value in data.items():
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
        elif hasattr(value, "pk") and not isinstance(value, (str, int, float, bool)):
            data[key] = value.pk
    return data


@app.get("/")
def root() -> dict[str, Any]:
    return envelope({"status": "online", "service": "PraxisGuard API"})


@app.get("/api/health")
def health() -> dict[str, Any]:
    return envelope({"status": "ok"})


@app.get("/api/ready")
def ready() -> dict[str, Any]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    pending = MigrationExecutor(connection).migration_plan(
        MigrationExecutor(connection).loader.graph.leaf_nodes()
    )
    if pending or not NetworkEquipment.objects.filter(is_active=True).exists():
        raise DependencyUnavailable("Database migrations are pending or machine registry is empty")
    return envelope({"status": "ready", "migrations": "applied", "registry": "non_empty"})


@app.get("/api/machines")
def machines(machine_type: Optional[str] = None, status: Optional[str] = None) -> dict[str, Any]:
    return envelope(registry.list_machines(category=machine_type or "", status=status or ""))


@app.get("/api/machines/{machine_id}")
def machine(machine_id: str, machine: Machine) -> dict[str, Any]:
    return envelope(registry.get_machine(machine.machine_id))


@app.get("/api/machines/{machine_id}/readings")
def readings(machine_id: str, machine: Machine, range: str = Query("24h", pattern="^(1h|6h|24h|7d)$"),
             max_points: int = Query(500, ge=1, le=2000)) -> dict[str, Any]:
    rows = telemetry_service.get_readings(machine.machine_id, start=timezone.now() -
                                          RANGE_WINDOWS[range], limit=max_points)
    return envelope([_reading_payload(row) for row in rows], {"range": range, "max_points": max_points})


@app.post("/api/ingest/reading", status_code=201)
def ingest(request: ReadingRequest) -> dict[str, Any]:
    machine_dependency(request.machine_id)
    row = telemetry_service.ingest_reading(**request.model_dump())
    return envelope(_reading_payload(row))


@app.post("/api/machines/{machine_id}/assess", status_code=202)
def assess(machine_id: str, machine: Machine, background_tasks: BackgroundTasks,
           mode: str = Query("deterministic")) -> dict[str, Any]:
    if mode.strip().upper() not in AgentRunMode.values:
        raise ValidationFailed("mode must be llm or deterministic")
    run = create_run(machine.machine_id, mode)
    background_tasks.add_task(execute_agent_run, str(run.run_id))
    return envelope(_run_payload(run), {"existing": False})


@app.post("/api/run_crew", status_code=202, deprecated=True)
def run_crew(request: CrewRequest, background_tasks: BackgroundTasks) -> dict[str, Any]:
    machine = machine_dependency(request.machine_id)
    if request.mode.strip().upper() not in AgentRunMode.values:
        raise ValidationFailed("mode must be llm or deterministic")
    run = create_run(machine.machine_id, request.mode)
    background_tasks.add_task(execute_agent_run, str(run.run_id))
    return envelope(_run_payload(run), {"existing": False})


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str) -> dict[str, Any]:
    try:
        run = AgentRun.objects.prefetch_related("steps").get(run_id=run_id)
    except (AgentRun.DoesNotExist, ValueError):
        raise NotFound("Unknown run")
    return envelope({"run": _run_payload(run), "steps": [
        {"id": step.pk, "sequence": step.sequence, "agent_name": step.agent_name, "task": step.task,
         "tool_name": step.tool_name, "status": step.status,
         "started_at": step.started_at.isoformat(), "finished_at": step.finished_at.isoformat()
         if step.finished_at else None, "input_summary": step.input_summary,
         "output_summary": step.output_summary, "error": step.error}
        for step in run.steps.all()
    ]})


@app.get("/api/runs/{run_id}/events")
def run_events(run_id: str, after_id: int = Query(0, ge=0)) -> dict[str, Any]:
    if not AgentRun.objects.filter(run_id=run_id).exists():
        raise NotFound("Unknown run")
    events = AgentRunStep.objects.filter(run_id=run_id, pk__gt=after_id).order_by("pk")
    return envelope([{"id": row.pk, "sequence": row.sequence, "status": row.status,
                      "agent_name": row.agent_name, "task": row.task,
                      "started_at": row.started_at.isoformat(),
                      "finished_at": row.finished_at.isoformat() if row.finished_at else None}
                     for row in events])


@app.get("/api/runs")
def runs(machine_id: Optional[str] = None) -> dict[str, Any]:
    if machine_id:
        machine_dependency(machine_id)
    query = AgentRun.objects.all()
    if machine_id:
        query = query.filter(machine_id=machine_id.strip().upper())
    return envelope([_run_payload(row) for row in query[:100]])


@app.get("/api/actions")
def actions(status: Optional[str] = None, machine_id: Optional[str] = None) -> dict[str, Any]:
    if machine_id:
        machine_dependency(machine_id)
    query = ProposedAction.objects.all()
    if status:
        query = query.filter(status=status.upper())
    if machine_id:
        query = query.filter(machine_id=machine_id.strip().upper())
    return envelope([_action_payload(row) for row in query[:100]])


@app.post("/api/actions/{action_id}/approve")
def approve(action_id: int) -> dict[str, Any]:
    try:
        return envelope(_action_payload(approve_action(action_id, None)))
    except ProposedAction.DoesNotExist:
        raise NotFound("Unknown action")


@app.post("/api/actions/{action_id}/reject")
def reject(action_id: int, reason: str = "") -> dict[str, Any]:
    try:
        return envelope(_action_payload(reject_action(action_id, None, reason)))
    except ProposedAction.DoesNotExist:
        raise NotFound("Unknown action")


@app.get("/api/tickets")
def tickets(machine_id: Optional[str] = None, limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    if machine_id:
        machine_dependency(machine_id)
    return envelope([ticket_payload(row) for row in maintenance.list_tickets(machine_id or "", limit)])


@app.post("/api/tickets", status_code=201)
def create_ticket_api(request: TicketCreateRequest) -> dict[str, Any]:
    machine_dependency(request.machine_id)
    return envelope(ticket_payload(create_ticket(**request.model_dump())))


@app.get("/api/tickets/{ticket_id}")
def ticket(ticket_id: str) -> dict[str, Any]:
    return envelope(ticket_payload(get_ticket(ticket_id)))


@app.post("/api/tickets/{ticket_id}/transition")
def transition(ticket_id: str, request: TicketTransitionRequest) -> dict[str, Any]:
    return envelope(ticket_payload(transition_ticket(ticket_id, request.status, actor=request.actor,
                                                      reason=request.reason, operator_note=request.operator_note)))


@app.get("/api/parts")
def parts(machine_model: str = "", limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    return envelope([_serialize_model(row) for row in maintenance.list_parts(machine_model, limit)])


@app.get("/api/orders")
def orders(machine_id: str = "", limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    if machine_id:
        machine_dependency(machine_id)
    return envelope([_serialize_model(row) for row in maintenance.list_orders(machine_id, limit)])


@app.get("/api/technicians")
def technicians(machine_id: str = "", limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    if machine_id:
        machine_dependency(machine_id)
    return envelope([_serialize_model(row) for row in maintenance.list_technician_slots(machine_id, limit)])


@app.get("/api/network/nodes")
def network_nodes() -> dict[str, Any]:
    return envelope([_serialize_model(row) for row in HospitalNetworkNode.objects.order_by("hospital_id")])


@app.get("/api/network/topology")
def network_topology() -> dict[str, Any]:
    return envelope(network.topology())


@app.get("/api/network", deprecated=True)
def legacy_network() -> dict[str, Any]:
    return network_topology()


@app.get("/api/logs")
def logs(limit: int = Query(50, ge=1, le=200), machine_id: Optional[str] = None) -> dict[str, Any]:
    if machine_id:
        machine_dependency(machine_id)
    return envelope([_log_payload(row) for row in audit.list_agent_logs(limit, machine_id)])


@app.get("/api/agent-logs", deprecated=True)
def agent_logs(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    return logs(limit)


@app.get("/api/telemetry/{machine_id}", deprecated=True)
def telemetry(machine_id: str, machine: Machine, limit: int = Query(100, ge=1, le=2000)) -> dict[str, Any]:
    rows = telemetry_service.get_readings(machine.machine_id, limit=limit)
    return envelope([_reading_payload(row) for row in rows])


@app.get("/api/maintenance", deprecated=True)
def legacy_maintenance(machine_id: Optional[str] = None, limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    return tickets(machine_id, limit)


@app.post("/api/maintenance", status_code=201, deprecated=True)
def legacy_create_maintenance(request: TicketCreateRequest) -> dict[str, Any]:
    return create_ticket_api(request)


@app.get("/api/maintenance/{ticket_id}", deprecated=True)
def legacy_ticket(ticket_id: str) -> dict[str, Any]:
    return ticket(ticket_id)


@app.post("/api/maintenance/{ticket_id}/transition", deprecated=True)
def legacy_transition(ticket_id: str, request: TicketTransitionRequest) -> dict[str, Any]:
    return transition(ticket_id, request)


@app.post("/api/demo/reset")
def demo_reset() -> dict[str, Any]:
    if not settings.PRAXIS_DEMO_MODE:
        raise HTTPException(status_code=404, detail="Demo mode is disabled")
    call_command("seed_praxis_data", "--reset", verbosity=0)
    return envelope({"status": "reset", "scope": "demo orders, tickets and technician bookings"})
