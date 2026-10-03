"""Thin CrewAI adapters for the shared PraxisGuard domain services."""

import json
import logging
from contextvars import ContextVar
from datetime import timedelta
from functools import wraps
from typing import Any, Callable, TypeVar

from django.utils import timezone
from core_db.models import AgentLog, AgentName, AgentRun, Severity
from core_db.services import Conflict, DependencyUnavailable, NotFound, ValidationFailed
from core_db.services import audit, maintenance, network, registry, risk, telemetry
from core_db.services.errors import ServiceError
from core_db.services.approval import propose_action
from core_db.services.runs import RunContext
try:
    from crewai.tools import tool
except ImportError:
    from crewai_tools import tool  # type: ignore

logger = logging.getLogger("praxisguard.tools")
F = TypeVar("F", bound=Callable[..., str])
_run_context: ContextVar[RunContext | None] = ContextVar("praxis_run_context", default=None)


def set_run_context(context: RunContext | None) -> Any:
    return _run_context.set(context)


def reset_run_context(token: Any) -> None:
    _run_context.reset(token)


def record_agent_callback(agent_name: str, task: str, output: Any, event: str) -> None:
    context = _run_context.get()
    if not context:
        return
    step = context.step(agent_name, task)
    step.complete(output)
    _log(agent_name, event, "N/A", "COMPLETED", 0.0, f"{event} callback completed")


def _json(payload: Any) -> str:
    return json.dumps(payload, default=str)


def _safe(fn: F) -> F:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        context = _run_context.get()
        machine_id = str(kwargs.get("machine_id") or (args[0] if args and isinstance(args[0], str) else "N/A"))
        step = context.step(
            getattr(fn, "__name__", "tool"), getattr(fn, "__doc__", "") or "",
            getattr(fn, "__name__", "tool"), f"args={args!r} kwargs={kwargs!r}",
        ) if context else None
        if context:
            _log("SYSTEM", "TOOL_STARTED", machine_id, "STARTED", 0.0, f"{fn.__name__} started")
        try:
            output = fn(*args, **kwargs)
            if step:
                step.complete(output)
            if context:
                _log("SYSTEM", "TOOL_COMPLETED", machine_id, "COMPLETED", 0.0, f"{fn.__name__} completed")
            return output
        except (ValidationFailed, NotFound, Conflict, DependencyUnavailable, ValueError) as exc:
            if step:
                step.fail(exc)
            if context:
                _log("SYSTEM", "TOOL_FAILED", machine_id, "FAILED", 0.0, f"{fn.__name__} failed", {"error": str(exc)})
            return _json({"ok": False, "error": str(exc), "retryable": False})
        except Exception as exc:  # noqa: BLE001
            if step:
                step.fail(exc)
            if context:
                _log("SYSTEM", "TOOL_FAILED", machine_id, "FAILED", 0.0, f"{fn.__name__} failed", {"error": str(exc)})
            logger.exception("tool %s failed", fn.__name__)
            return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}", "retryable": True})
    return wrapper  # type: ignore[return-value]


def _log(agent: str, action: str, machine_id: str, status: str, risk_score: float,
         recommendation: str, details: dict[str, Any] | None = None) -> int:
    return AgentLog.objects.create(agent_name=agent, action_type=action, machine_id=machine_id,
                                   status=status, risk_score=risk_score,
                                   recommendation=recommendation, details=details or {},
                                   run_id=_run_context.get().run_id if _run_context.get() else None).pk


def _propose(action: str, details: dict[str, Any]) -> str:
    action_types = {
        "order_replacement_part": "ORDER_PART",
        "schedule_certified_technician": "BOOK_TECHNICIAN",
        "negotiate_patient_slot": "NEGOTIATE_PATIENT_SLOT",
        "reserve_backup_equipment": "RESERVE_BACKUP",
        "dispatch_medical_courier": "DISPATCH_COURIER",
        "schedule_rapid_sterilization_protocol": "SCHEDULE_STERILIZATION",
        "send_charge_nurse_alert": "SEND_ALERT",
    }
    machine_id = str(details.get("machine_id", ""))
    row = propose_action(
        action_types[action], details, machine_id=machine_id,
        run=AgentRun.objects.filter(run_id=_run_context.get().run_id).first()
        if _run_context.get() else None,
    )
    return _json({"ok": True, "proposed_action": action, "proposal_id": row.pk,
                  "status": row.status, "simulated": row.is_simulated})


@tool("read_sensor_window")
@_safe
def read_sensor_window(machine_id: str, window_minutes: int = 30) -> str:
    """Read recent telemetry for a registered machine."""
    rows = telemetry.get_readings(machine_id, start=timezone.now() - timedelta(minutes=window_minutes))
    if not rows:
        raise ValidationFailed(f"No telemetry found for machine '{machine_id}' in the last {window_minutes} min")
    return _json({"ok": True, "machine_id": machine_id, "machine_model": rows[-1].machine_model,
                  "source": rows[-1].source, "window_minutes": window_minutes,
                  "telemetry": {"samples": len(rows), "vibration_mm_s": {"mean": sum(r.vibration_mm_s for r in rows) / len(rows), "max": max(r.vibration_mm_s for r in rows)},
                                "temperature_c": {"mean": sum(r.temperature_c for r in rows) / len(rows), "max": max(r.temperature_c for r in rows)},
                                "pressure_kpa": {"mean": sum(r.pressure_kpa for r in rows) / len(rows), "max": max(r.pressure_kpa for r in rows)},
                                "error_codes": [r.error_code for r in rows if r.error_code]}})


@tool("calculate_failure_probability")
@_safe
def calculate_failure_probability(machine_id: str, window_minutes: int = 30) -> str:
    """Calculate and log a heuristic failure probability."""
    result = risk.score_machine(machine_id, window_minutes)
    payload = {"ok": True, "machine_id": machine_id, **result, "handoff": "CONTINGENCY" if result["pof_72h"] >= .95 else "LOGISTICS" if result["pof_72h"] >= .70 else "NONE",
               "urgency_level": "CRITICAL" if result["pof_72h"] >= .85 else "URGENT" if result["pof_72h"] >= .70 else "ROUTINE"}
    payload["log_id"] = _log(AgentName.SENSOR, "POF_ASSESSMENT", machine_id, result["severity"], result["pof_72h"], f"72h PoF={result['pof_72h']:.2f}", result["inputs"])
    return _json(payload)


@tool("check_parts_inventory")
@_safe
def check_parts_inventory(machine_model: str, part_sku: str) -> str:
    """Check spare-part inventory."""
    return _json(maintenance.check_parts_inventory(machine_model, part_sku))


@tool("order_replacement_part")
@_safe
def order_replacement_part(part_sku: str, supplier_id: str, machine_id: str = "", quantity: int = 1) -> str:
    """Order a replacement part through the maintenance service."""
    return _propose("order_replacement_part", {"part_sku": part_sku, "supplier_id": supplier_id,
                                               "machine_id": machine_id, "quantity": quantity})


@tool("schedule_certified_technician")
@_safe
def schedule_certified_technician(machine_id: str, urgency_level: str) -> str:
    """Schedule a certified technician."""
    return _propose("schedule_certified_technician", {"machine_id": machine_id, "urgency_level": urgency_level})


@tool("negotiate_patient_slot")
@_safe
def negotiate_patient_slot(ward_id: str, bed_id: str, machine_id: str = "") -> str:
    """Schedule a simulated low-census downtime window."""
    return _propose("negotiate_patient_slot", {"ward_id": ward_id, "bed_id": bed_id, "machine_id": machine_id})


@tool("commit_agent_decision")
@_safe
def commit_agent_decision(agent_name: str, machine_id: str, status: str, risk_score: float, recommendation: str, details_json: str = "{}") -> str:
    """Append an agent decision to the audit log."""
    name = agent_name.strip().upper()
    if name not in AgentName.values or not 0 <= risk_score <= 1:
        raise ValidationFailed("invalid agent_name or risk_score")
    try:
        details = json.loads(details_json)
    except json.JSONDecodeError:
        details = {"raw": details_json}
    return _json({"ok": True, "log_id": _log(name, "DECISION_COMMITTED", machine_id, status, risk_score, recommendation, details if isinstance(details, dict) else {"value": details})})


@tool("query_affiliated_hospitals_api")
@_safe
def query_affiliated_hospitals_api(machine_type: str, geo_radius_km: float = 50.0) -> str:
    """Search simulated affiliated-hospital backup inventory."""
    hits = network.search_backup(machine_type, geo_radius_km)
    _log(AgentName.CONTINGENCY, "NETWORK_SEARCH", "N/A", "SEARCHED", 0.0, f"{len(hits)} hospital(s)", {"hits": [h.hospital_id for h in hits]})
    return _json({"ok": True, "count": len(hits), "results": [vars(h) for h in hits[:5]]})


@tool("reserve_backup_equipment")
@_safe
def reserve_backup_equipment(hospital_id: str, machine_id: str, for_machine_id: str = "") -> str:
    """Reserve available certified backup equipment."""
    return _propose("reserve_backup_equipment", {"hospital_id": hospital_id, "machine_id": machine_id,
                                                 "for_machine_id": for_machine_id})


@tool("dispatch_medical_courier")
@_safe
def dispatch_medical_courier(origin: str, destination: str, priority: str = "EMERGENCY") -> str:
    """Dispatch a simulated medical courier."""
    return _propose("dispatch_medical_courier", {"origin": origin, "destination": destination, "priority": priority})


@tool("schedule_rapid_sterilization_protocol")
@_safe
def schedule_rapid_sterilization_protocol(machine_id: str) -> str:
    """Schedule a simulated sterilization protocol."""
    return _propose("schedule_rapid_sterilization_protocol", {"machine_id": machine_id})


@tool("send_charge_nurse_alert")
@_safe
def send_charge_nurse_alert(machine_id: str, severity: str, message: str, channels: str = "sms,whatsapp,slack") -> str:
    """Send a simulated charge-nurse alert."""
    if severity.strip().upper() not in Severity.values:
        raise ValidationFailed(f"severity must be one of {list(Severity.values)}")
    return _propose("send_charge_nurse_alert", {
        "machine_id": machine_id, "severity": severity.strip().upper(), "message": message,
        "channels": [c.strip() for c in channels.split(",") if c.strip()],
    })


SENSOR_TOOLS = [read_sensor_window, calculate_failure_probability]
LOGISTICS_TOOLS = [check_parts_inventory, order_replacement_part, schedule_certified_technician,
                   negotiate_patient_slot, commit_agent_decision]
CONTINGENCY_TOOLS = [query_affiliated_hospitals_api, reserve_backup_equipment,
                     dispatch_medical_courier, schedule_rapid_sterilization_protocol,
                     send_charge_nurse_alert]
