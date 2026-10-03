"""PraxisGuard agent tools (Option B: direct Django ORM access).

Conventions (06_RULES.md):
* Every tool returns a JSON *string* (LLM-friendly) with an `ok` flag and never raises.
  - ValueError            -> {"ok": false, "retryable": false}  (bad input; agent should fix args)
  - any other Exception   -> {"ok": false, "retryable": true}
* Every state-changing tool also appends a row to AgentLog (audit trail / console feed).
* Tools are sync. Run the crew from a sync context (FastAPI BackgroundTasks with a plain `def`)
  or Django raises SynchronousOnlyOperation.

Django must be configured (django.setup()) BEFORE this module is imported.
"""
import csv
import json
import logging
import math
import os
import uuid
from collections import deque
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

try:  # crewai >= 0.80
    from crewai.tools import tool
except ImportError:  # older crewai_tools releases
    from crewai_tools import tool  # type: ignore

from core_db.models import (
    AgentLog,
    AgentName,
    MaintenanceTicket,
    NetworkEquipment,
    PartOrder,
    SensorReading,
    Severity,
    SparePartInventory,
    TechnicianSchedule,
)

from . import mock_services as ext

logger = logging.getLogger("praxisguard.tools")

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #
POF_WARNING, POF_CRITICAL, POF_EMERGENCY = 0.70, 0.85, 0.95
URGENCY_SLA_HOURS: Dict[str, int] = {"ROUTINE": 48, "URGENT": 24, "CRITICAL": 6}
OPEN_TICKET_STATES = (MaintenanceTicket.Status.OPEN, MaintenanceTicket.Status.IN_PROGRESS)
FATAL_ERROR_CODES = {"E-MOTOR-FAIL", "E-OVERTEMP", "E-BEARING", "E-BLOWER-STALL"}

# (normal, critical) per signal. Tune to your simulator via settings.PRAXIS_THRESHOLDS.
DEFAULT_THRESHOLDS: Dict[str, Tuple[float, float]] = {
    "vibration_mm_s": (2.0, 7.1),
    "temperature_c": (40.0, 75.0),
    "pressure_kpa": (2.5, 5.0),  # peak circuit pressure
}

F = TypeVar("F", bound=Callable[..., str])


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #
def _json(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, default=str)


def _safe(fn: F) -> F:
    """Error boundary: tools must never raise into the agent loop."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return fn(*args, **kwargs)
        except ValueError as exc:
            return _json({"ok": False, "error": str(exc), "retryable": False})
        except Exception as exc:  # noqa: BLE001
            logger.exception("tool %s failed", fn.__name__)
            return _json({"ok": False, "error": f"{type(exc).__name__}: {exc}", "retryable": True})

    return wrapper  # type: ignore[return-value]


def _log(
    agent: str,
    action: str,
    machine_id: str,
    status: str,
    risk_score: float,
    recommendation: str,
    details: Optional[Dict[str, Any]] = None,
) -> int:
    row = AgentLog.objects.create(
        agent_name=agent,
        action_type=action,
        machine_id=machine_id,
        status=status,
        risk_score=risk_score,
        recommendation=recommendation,
        details=json.loads(json.dumps(details or {}, default=str)),
    )
    return row.pk


def _thresholds() -> Dict[str, Tuple[float, float]]:
    return {**DEFAULT_THRESHOLDS, **getattr(settings, "PRAXIS_THRESHOLDS", {})}


def _machine_model(machine_id: str) -> str:
    latest = (
        SensorReading.objects.filter(machine_id=machine_id)
        .exclude(machine_model="")
        .values_list("machine_model", flat=True)
        .first()
    )
    return latest or getattr(settings, "PRAXIS_DEFAULT_MACHINE_MODEL", "VentPro-V500")


def _latest_pof(machine_id: str) -> Tuple[float, str]:
    row = (
        AgentLog.objects.filter(machine_id=machine_id, action_type="POF_ASSESSMENT")
        .order_by("-timestamp")
        .first()
    )
    return (row.risk_score, row.status) if row else (0.0, Severity.WARNING)


def _ticket_for(machine_id: str) -> MaintenanceTicket:
    ticket = (
        MaintenanceTicket.objects.filter(machine_id=machine_id, status__in=OPEN_TICKET_STATES)
        .order_by("-created_at")
        .first()
    )
    if ticket:
        return ticket
    pof, sev = _latest_pof(machine_id)
    return MaintenanceTicket.objects.create(
        ticket_id=f"MT-{uuid.uuid4().hex[:8].upper()}",
        machine_id=machine_id,
        severity=sev if sev in Severity.values else Severity.WARNING,
        pof=pof,
    )


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def _mean(xs: List[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


# --------------------------------------------------------------------------- #
# Telemetry loading (Django ORM first, live CSV fallback)
# --------------------------------------------------------------------------- #
def _pick(row: Dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return row[k]
    return None


def _load_csv(machine_id: str, window_minutes: int) -> List[Dict[str, Any]]:
    """Tail of live_sensor_stream.csv (simulator writes a row every ~5 s)."""
    default = Path(getattr(settings, "BASE_DIR", ".")) / "live_sensor_stream.csv"
    path = Path(getattr(settings, "LIVE_SENSOR_CSV", default))
    if not path.exists():
        return []
    tail: deque = deque(maxlen=max(1, window_minutes * 12))
    with path.open(newline="") as fh:
        for row in csv.DictReader(fh):
            rid = _pick(row, "machine_id", "device_id")
            if rid is None or rid == machine_id:
                tail.append(row)
    out: List[Dict[str, Any]] = []
    for r in tail:
        try:
            out.append(
                {
                    "vibration_mm_s": float(_pick(r, "vibration_mm_s", "vibration") or 0.0),
                    "temperature_c": float(_pick(r, "temperature_c", "temperature") or 0.0),
                    "pressure_kpa": float(_pick(r, "pressure_kpa", "pressure") or 0.0),
                    "error_code": str(_pick(r, "error_code", "error") or ""),
                    "timestamp": _pick(r, "timestamp", "ts"),
                }
            )
        except (TypeError, ValueError):
            continue  # simulator may be mid-write; skip torn rows
    return out


def _load_window(machine_id: str, window_minutes: int) -> Tuple[List[Dict[str, Any]], str]:
    cutoff = timezone.now() - timedelta(minutes=window_minutes)
    qs = SensorReading.objects.filter(machine_id=machine_id, timestamp__gte=cutoff).order_by("timestamp")[:2000]
    rows = [
        {
            "vibration_mm_s": r.vibration_mm_s,
            "temperature_c": r.temperature_c,
            "pressure_kpa": r.pressure_kpa,
            "error_code": r.error_code,
            "timestamp": r.timestamp,
        }
        for r in qs
    ]
    if rows:
        return rows, "django_orm"
    rows = _load_csv(machine_id, window_minutes)
    if not rows:
        raise ValueError(f"No telemetry found for machine '{machine_id}' in the last {window_minutes} min")
    return rows, "live_sensor_stream.csv"


def _telemetry_summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    vib = [r["vibration_mm_s"] for r in rows]
    tmp = [r["temperature_c"] for r in rows]
    prs = [r["pressure_kpa"] for r in rows]
    codes = [r["error_code"] for r in rows if r["error_code"]]
    return {
        "samples": len(rows),
        "vibration_mm_s": {"mean": round(_mean(vib), 2), "max": round(max(vib), 2)},
        "temperature_c": {"mean": round(_mean(tmp), 1), "max": round(max(tmp), 1)},
        "pressure_kpa": {"mean": round(_mean(prs), 2), "peak": round(max(prs), 2)},
        "error_codes": sorted(set(codes)),
        "error_rate": round(len(codes) / len(rows), 3),
        "last_timestamp": rows[-1]["timestamp"],
    }


def _compute_pof(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Deterministic heuristic: weighted stress score -> logistic -> 72h PoF."""
    th = _thresholds()

    def stress(value: float, key: str) -> float:
        normal, critical = th[key]
        return _clamp((value - normal) / (critical - normal))

    half = len(rows) // 2
    first, second = rows[:half] or rows, rows[half:] or rows
    vib_recent = _mean([r["vibration_mm_s"] for r in second])
    vib_early = _mean([r["vibration_mm_s"] for r in first])
    vib_range = th["vibration_mm_s"][1] - th["vibration_mm_s"][0]

    codes = [r["error_code"] for r in rows if r["error_code"]]
    err_stress = _clamp(len(codes) / len(rows) * 2 + (0.5 if FATAL_ERROR_CODES & set(codes) else 0.0))

    s = {
        "vibration": stress(vib_recent, "vibration_mm_s"),
        "temperature": stress(_mean([r["temperature_c"] for r in second]), "temperature_c"),
        "pressure_spike": stress(max(r["pressure_kpa"] for r in rows), "pressure_kpa"),
        "error_codes": err_stress,
    }
    trend = 0.10 * _clamp((vib_recent - vib_early) / vib_range)
    composite = 0.35 * s["vibration"] + 0.30 * s["temperature"] + 0.15 * s["pressure_spike"] + 0.20 * s["error_codes"] + trend
    pof = 1.0 / (1.0 + math.exp(-8.0 * (composite - 0.5)))
    drivers = [f"{k}={v:.2f}" for k, v in sorted(s.items(), key=lambda kv: -kv[1])[:3]]
    return {"pof": round(pof, 4), "composite": round(composite, 3), "drivers": drivers, "trend_bonus": round(trend, 3)}


def _classify(pof: float) -> Tuple[str, str, str]:
    """-> (severity, handoff_agent, urgency_level)."""
    if pof >= POF_EMERGENCY:
        return Severity.EMERGENCY, "CONTINGENCY", "CRITICAL"
    if pof >= POF_CRITICAL:
        return Severity.CRITICAL, "LOGISTICS", "CRITICAL"
    if pof >= POF_WARNING:
        return Severity.WARNING, "LOGISTICS", "URGENT"
    return Severity.NORMAL, "NONE", "ROUTINE"


# =========================================================================== #
# AGENT 1: SENSOR TOOLS
# =========================================================================== #
@tool("read_sensor_window")
@_safe
def read_sensor_window(machine_id: str, window_minutes: int = 30) -> str:
    """Read the recent sliding window of IoT telemetry for one machine and return summary
    statistics (vibration, temperature, pressure peaks, error codes).

    Args:
        machine_id: Machine identifier, e.g. 'VENT-ICU-01'.
        window_minutes: Look-back window in minutes (1-240).
    """
    if not 1 <= window_minutes <= 240:
        raise ValueError("window_minutes must be between 1 and 240")
    rows, source = _load_window(machine_id, window_minutes)
    return _json(
        {
            "ok": True,
            "machine_id": machine_id,
            "machine_model": _machine_model(machine_id),
            "source": source,
            "window_minutes": window_minutes,
            "telemetry": _telemetry_summary(rows),
        }
    )


@tool("calculate_failure_probability")
@_safe
def calculate_failure_probability(machine_id: str, window_minutes: int = 30) -> str:
    """Compute the 72-hour Probability of Failure (PoF) for a machine from its recent telemetry,
    classify severity (WARNING >= 0.70, CRITICAL >= 0.85, EMERGENCY >= 0.95) and decide the
    handoff: LOGISTICS (schedule maintenance), CONTINGENCY (re-route patients), or NONE.
    Persists the assessment to AgentLog.

    Args:
        machine_id: Machine identifier, e.g. 'VENT-ICU-01'.
        window_minutes: Look-back window in minutes (1-240).
    """
    if not 1 <= window_minutes <= 240:
        raise ValueError("window_minutes must be between 1 and 240")
    rows, source = _load_window(machine_id, window_minutes)
    result = _compute_pof(rows)
    severity, handoff, urgency = _classify(result["pof"])
    summary = _telemetry_summary(rows)
    model = _machine_model(machine_id)
    payload = {
        "ok": True,
        "machine_id": machine_id,
        "machine_model": model,
        "pof_72h": result["pof"],
        "severity": severity,
        "handoff": handoff,
        "urgency_level": urgency,
        "top_drivers": result["drivers"],
        "telemetry": summary,
        "source": source,
    }
    payload["log_id"] = _log(
        AgentName.SENSOR,
        "POF_ASSESSMENT",
        machine_id,
        severity,
        result["pof"],
        f"72h PoF={result['pof']:.2f} ({severity}); handoff={handoff}; drivers={', '.join(result['drivers'])}",
        {"machine_model": model, "telemetry": summary, "composite": result["composite"], "source": source},
    )
    return _json(payload)


# =========================================================================== #
# AGENT 2: LOGISTICS TOOLS
# =========================================================================== #
@tool("check_parts_inventory")
@_safe
def check_parts_inventory(machine_model: str, part_sku: str) -> str:
    """Check on-hand stock of a spare part for a machine model.

    Args:
        machine_model: e.g. 'VentPro-V500'.
        part_sku: e.g. 'VP5-BRG-01'.
    """
    part = SparePartInventory.objects.filter(
        machine_model__iexact=machine_model.strip(), part_sku__iexact=part_sku.strip()
    ).first()
    if part is None:
        return _json({"ok": True, "found": False, "action_hint": "ORDER", "note": "SKU not in local inventory"})
    return _json(
        {
            "ok": True,
            "found": True,
            "part_sku": part.part_sku,
            "part_name": part.part_name,
            "quantity_on_hand": part.quantity_on_hand,
            "in_stock": part.quantity_on_hand > 0,
            "preferred_supplier_id": part.preferred_supplier_id,
            "unit_cost": part.unit_cost,
            "warehouse_location": part.warehouse_location,
            "action_hint": "USE_STOCK" if part.quantity_on_hand > 0 else "ORDER",
        }
    )


@tool("order_replacement_part")
@_safe
def order_replacement_part(part_sku: str, supplier_id: str, machine_id: str = "", quantity: int = 1) -> str:
    """Order a replacement part from a supplier. Idempotent: returns the existing open order if one
    already exists for the same SKU and machine.

    Args:
        part_sku: SKU to order, e.g. 'VP5-BLW-02'.
        supplier_id: One of SUP-MEDPARTS, SUP-BIOTECH (express), SUP-GLOBALMED (slow/cheap).
        machine_id: Machine the part is for (links the order to its maintenance ticket).
        quantity: Units to order (default 1).
    """
    open_states = (PartOrder.Status.ORDERED, PartOrder.Status.IN_TRANSIT)
    if machine_id:
        existing = PartOrder.objects.filter(part_sku=part_sku, machine_id=machine_id, status__in=open_states).first()
        if existing:
            return _json({"ok": True, "duplicate": True, "order_id": existing.order_id, "eta": existing.eta,
                          "status": existing.status})
    quote = ext.supplier_place_order(part_sku, supplier_id, quantity)
    with transaction.atomic():
        order = PartOrder.objects.create(
            order_id=quote.order_id, part_sku=quote.part_sku, supplier_id=quote.supplier_id,
            machine_id=machine_id, quantity=quote.quantity, unit_cost=quote.unit_cost,
            status=PartOrder.Status.IN_TRANSIT, eta=quote.eta,
        )
        if machine_id:
            ticket = _ticket_for(machine_id)
            ticket.part_order = order
            ticket.save(update_fields=["part_order", "updated_at"])
    _log(AgentName.LOGISTICS, "PART_ORDERED", machine_id or "N/A", "PARTS_ORDERED", _latest_pof(machine_id)[0] if machine_id else 0.0,
         f"Ordered {quantity}x {part_sku} from {quote.supplier_id}, ETA {quote.eta:%d %b %H:%M}",
         {"order_id": order.order_id, "unit_cost": quote.unit_cost, "lead_time_hours": quote.lead_time_hours})
    return _json({"ok": True, "duplicate": False, "order_id": order.order_id, "supplier_id": quote.supplier_id,
                  "unit_cost": quote.unit_cost, "lead_time_hours": quote.lead_time_hours, "eta": quote.eta})


@tool("schedule_certified_technician")
@_safe
def schedule_certified_technician(machine_id: str, urgency_level: str) -> str:
    """Book the earliest free slot of a technician certified for this machine's model.

    Args:
        machine_id: Machine to service.
        urgency_level: ROUTINE (within 48h), URGENT (within 24h) or CRITICAL (within 6h).
    """
    urgency = urgency_level.strip().upper()
    if urgency not in URGENCY_SLA_HOURS:
        raise ValueError(f"urgency_level must be one of {sorted(URGENCY_SLA_HOURS)}")
    model = _machine_model(machine_id).lower()
    now = timezone.now()
    deadline = now + timedelta(hours=URGENCY_SLA_HOURS[urgency])
    candidates = [
        s for s in TechnicianSchedule.objects.filter(is_booked=False, slot_start__gte=now).order_by("slot_start")[:50]
        if model in [str(c).lower() for c in s.certifications]
    ]
    for cand in candidates:
        with transaction.atomic():
            slot = TechnicianSchedule.objects.select_for_update().get(pk=cand.pk)
            if slot.is_booked:  # lost a race, try next
                continue
            slot.is_booked, slot.booked_for_machine, slot.urgency, slot.booked_at = True, machine_id, urgency, now
            slot.save()
            ticket = _ticket_for(machine_id)
            ticket.technician_slot = slot
            ticket.save(update_fields=["technician_slot", "updated_at"])
        within_sla = slot.slot_start <= deadline
        _log(AgentName.LOGISTICS, "TECHNICIAN_SCHEDULED", machine_id, "TECH_SCHEDULED", ticket.pof,
             f"{slot.technician_name} booked {slot.slot_start:%d %b %H:%M} ({urgency}, SLA {'met' if within_sla else 'MISSED'})",
             {"technician_id": slot.technician_id, "slot_id": slot.pk, "ticket_id": ticket.ticket_id})
        return _json({"ok": True, "technician_id": slot.technician_id, "technician_name": slot.technician_name,
                      "slot_start": slot.slot_start, "slot_end": slot.slot_end, "ticket_id": ticket.ticket_id,
                      "urgency": urgency, "within_sla": within_sla})
    return _json({"ok": False, "error": f"No free technician certified for '{model}'", "retryable": False})


@tool("negotiate_patient_slot")
@_safe
def negotiate_patient_slot(ward_id: str, bed_id: str, machine_id: str = "") -> str:
    """Negotiate with the hospital patient-scheduling system for the least disruptive downtime
    window for the machine's bed. If the machine already has a technician booked, the window is
    aligned to that appointment. Returns window, number of patients displaced and a swing bed.

    Args:
        ward_id: Ward identifier, e.g. 'ICU-A'.
        bed_id: Bed identifier, e.g. 'ICU-A-07'.
        machine_id: Machine being serviced (links the window to its maintenance ticket).
    """
    ticket = _ticket_for(machine_id) if machine_id else None
    target = ticket.technician_slot.slot_start if ticket and ticket.technician_slot else None
    slot = ext.find_low_census_window(ward_id, bed_id, target)
    if ticket:
        ticket.ward_id, ticket.bed_id = ward_id, bed_id
        ticket.patient_window_start, ticket.patient_window_end = slot.window_start, slot.window_end
        ticket.save(update_fields=["ward_id", "bed_id", "patient_window_start", "patient_window_end", "updated_at"])
    _log(AgentName.LOGISTICS, "PATIENT_SLOT_NEGOTIATED", machine_id or "N/A", "DOWNTIME_PLANNED",
         ticket.pof if ticket else 0.0,
         f"Downtime {slot.window_start:%d %b %H:%M}-{slot.window_end:%H:%M} on {bed_id}; "
         f"{slot.expected_patients_displaced} patient(s) displaced",
         {"swing_bed_id": slot.swing_bed_id, "ward_id": ward_id, "bed_id": bed_id})
    return _json({"ok": True, "window_start": slot.window_start, "window_end": slot.window_end,
                  "expected_patients_displaced": slot.expected_patients_displaced, "swing_bed_id": slot.swing_bed_id})


@tool("commit_agent_decision")
@_safe
def commit_agent_decision(
    agent_name: str, machine_id: str, status: str, risk_score: float, recommendation: str, details_json: str = "{}"
) -> str:
    """Persist a final structured decision/dispatch summary to the central AgentLog.

    Args:
        agent_name: SENSOR, LOGISTICS or CONTINGENCY.
        machine_id: Machine the decision concerns.
        status: Short status label, e.g. 'MAINTENANCE_SCHEDULED' or 'PATIENTS_REROUTED'.
        risk_score: Latest PoF (0-1).
        recommendation: Human-readable summary of what was done and why.
        details_json: Optional JSON object string with extra structured data (ids, ETAs).
    """
    name = agent_name.strip().upper()
    if name not in AgentName.values:
        raise ValueError(f"agent_name must be one of {list(AgentName.values)}")
    if not 0.0 <= risk_score <= 1.0:
        raise ValueError("risk_score must be between 0 and 1")
    try:
        details = json.loads(details_json)
        if not isinstance(details, dict):
            details = {"value": details}
    except json.JSONDecodeError:
        details = {"raw": details_json}
    log_id = _log(name, "DECISION_COMMITTED", machine_id, status, risk_score, recommendation, details)
    return _json({"ok": True, "log_id": log_id})


# =========================================================================== #
# AGENT 3: CONTINGENCY TOOLS
# =========================================================================== #
@tool("query_affiliated_hospitals_api")
@_safe
def query_affiliated_hospitals_api(machine_type: str, geo_radius_km: float = 50.0) -> str:
    """Search the affiliated hospital network for certified, available backup equipment of a type,
    sorted by distance (closest first).

    Args:
        machine_type: Equipment type, e.g. 'ventilator'.
        geo_radius_km: Search radius around the home hospital in km.
    """
    hits = ext.search_network(machine_type, geo_radius_km)
    _log(AgentName.CONTINGENCY, "NETWORK_SEARCH", "N/A", "SEARCHED", 0.0,
         f"{len(hits)} hospital(s) with available {machine_type} within {geo_radius_km:.0f} km",
         {"hits": [h.hospital_id for h in hits]})
    return _json({"ok": True, "count": len(hits), "results": [vars(h) for h in hits[:5]]})


@tool("reserve_backup_equipment")
@_safe
def reserve_backup_equipment(hospital_id: str, machine_id: str, for_machine_id: str = "") -> str:
    """Reserve a specific backup machine at an affiliated hospital. Fails if it is no longer available.

    Args:
        hospital_id: Hospital owning the backup machine, e.g. 'MH-NORTH'.
        machine_id: Backup machine to reserve, e.g. 'VENT-N-01'.
        for_machine_id: The failing home machine this backup replaces.
    """
    with transaction.atomic():
        eq = (
            NetworkEquipment.objects.select_for_update()
            .select_related("node")
            .filter(machine_id=machine_id, node__hospital_id=hospital_id)
            .first()
        )
        if eq is None:
            raise ValueError(f"Machine '{machine_id}' not found at hospital '{hospital_id}'")
        if eq.node.is_home:
            return _json({"ok": False, "error": f"{machine_id} is part of the home fleet and cannot be reserved as backup",
                          "retryable": False})
        if not eq.is_active:
            return _json({"ok": False, "error": f"{machine_id} is inactive",
                          "retryable": False})
        if eq.status != NetworkEquipment.Status.AVAILABLE or not eq.is_certified:
            return _json({"ok": False, "error": f"{machine_id} is {eq.status} / certified={eq.is_certified}",
                          "retryable": False})
        eq.status, eq.reserved_for, eq.reserved_at = NetworkEquipment.Status.RESERVED, for_machine_id, timezone.now()
        eq.save()
    _log(AgentName.CONTINGENCY, "BACKUP_RESERVED", for_machine_id or machine_id, "BACKUP_RESERVED", 1.0,
         f"Reserved {machine_id} at {eq.node.name}", {"hospital_id": hospital_id, "backup_machine": machine_id})
    return _json({"ok": True, "hospital_id": hospital_id, "machine_id": machine_id, "hospital_name": eq.node.name})


@tool("dispatch_medical_courier")
@_safe
def dispatch_medical_courier(origin: str, destination: str, priority: str = "EMERGENCY") -> str:
    """Dispatch a medical courier between two hospitals (use hospital_ids, e.g. origin='MH-NORTH',
    destination='MH-HOME' to bring a backup machine to the home hospital).

    Args:
        origin: Pickup hospital_id.
        destination: Drop-off hospital_id.
        priority: EMERGENCY (default), URGENT or ROUTINE.
    """
    job = ext.courier_dispatch(origin, destination, priority)
    _log(AgentName.CONTINGENCY, "COURIER_DISPATCHED", "N/A", "IN_TRANSIT", 1.0,
         f"{job.priority} courier {origin} -> {destination}, ETA {job.eta_minutes} min", vars(job))
    return _json({"ok": True, **vars(job)})


@tool("schedule_rapid_sterilization_protocol")
@_safe
def schedule_rapid_sterilization_protocol(machine_id: str) -> str:
    """Schedule the rapid sterilization protocol for a machine (e.g. backup ventilator on arrival).

    Args:
        machine_id: Machine to sterilize.
    """
    job = ext.sterilization_job(machine_id)
    NetworkEquipment.objects.filter(machine_id=machine_id).update(last_sterilized_at=job.completes_at)
    _log(AgentName.CONTINGENCY, "STERILIZATION_SCHEDULED", machine_id, "STERILIZING", 1.0,
         f"Rapid sterilization {job.protocol_id}, ready in {job.duration_min} min", vars(job))
    return _json({"ok": True, **vars(job)})


@tool("send_charge_nurse_alert")
@_safe
def send_charge_nurse_alert(machine_id: str, severity: str, message: str, channels: str = "sms,whatsapp,slack") -> str:
    """Send an emergency alert to the charge nurse through the n8n webhook (SMS/WhatsApp/Slack).
    Falls back to a logged dry-run when N8N_WEBHOOK_URL is not configured.

    Args:
        machine_id: Machine concerned.
        severity: WARNING, CRITICAL or EMERGENCY.
        message: Short plain-language alert text (what failed, where the backup comes from, ETA).
        channels: Comma-separated channels for n8n to fan out to.
    """
    sev = severity.strip().upper()
    if sev not in Severity.values:
        raise ValueError(f"severity must be one of {list(Severity.values)}")
    payload = {"machine_id": machine_id, "severity": sev, "message": message,
               "channels": [c.strip() for c in channels.split(",") if c.strip()],
               "sent_at": timezone.now().isoformat(), "source": "praxisguard"}
    url = os.getenv("N8N_WEBHOOK_URL", "")
    delivered = False
    if url:
        resp = requests.post(url, json=payload, timeout=5)
        resp.raise_for_status()
        delivered = True
    _log(AgentName.CONTINGENCY, "ALERT_SENT", machine_id, "NURSE_NOTIFIED" if delivered else "ALERT_DRY_RUN",
         1.0, message, {**payload, "delivered": delivered})
    return _json({"ok": True, "delivered": delivered, "mode": "webhook" if delivered else "dry_run"})


# --------------------------------------------------------------------------- #
# Per-agent toolkits (import these in hackathon_core.agents.crew)
# --------------------------------------------------------------------------- #
SENSOR_TOOLS = [read_sensor_window, calculate_failure_probability]
LOGISTICS_TOOLS = [check_parts_inventory, order_replacement_part, schedule_certified_technician,
                   negotiate_patient_slot, commit_agent_decision]
CONTINGENCY_TOOLS = [query_affiliated_hospitals_api, reserve_backup_equipment, dispatch_medical_courier,
                     schedule_rapid_sterilization_protocol, send_charge_nurse_alert, commit_agent_decision]

__all__ = ["SENSOR_TOOLS", "LOGISTICS_TOOLS", "CONTINGENCY_TOOLS"]