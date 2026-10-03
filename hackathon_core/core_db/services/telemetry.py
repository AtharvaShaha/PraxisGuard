"""Validated telemetry ingestion and reads."""

from datetime import datetime, timedelta
from math import isfinite
from typing import Any, Iterable, Optional

from django.conf import settings
from django.utils import timezone

from core_db.models import NetworkEquipment, SensorReading

from .errors import Conflict, NotFound, ValidationFailed

STALE_AFTER_SECONDS = int(getattr(settings, "STALE_AFTER_SECONDS", 120))
VALID_SOURCES = {"simulated", "device"}
RANGES = {
    "vibration_mm_s": (0.0, 100.0),
    "temperature_c": (-50.0, 150.0),
    "pressure_kpa": (0.0, 100.0),
}


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(float(value)):
        raise ValidationFailed(f"{name} must be a finite number")
    result = float(value)
    low, high = RANGES[name]
    if not low <= result <= high:
        raise ValidationFailed(f"{name} must be between {low} and {high}")
    return result


def ingest_reading(
    machine_id: str,
    vibration_mm_s: Any,
    temperature_c: Any,
    pressure_kpa: Any,
    error_code: str = "",
    machine_model: str = "",
    ward_id: str = "",
    timestamp: Optional[datetime] = None,
    source: str = "device",
) -> SensorReading:
    """Validate and persist the only supported form of sensor ingestion."""
    machine_id = machine_id.strip()
    if not machine_id:
        raise ValidationFailed("machine_id is required")
    if source not in VALID_SOURCES:
        raise ValidationFailed("source must be 'simulated' or 'device'")
    machine = NetworkEquipment.objects.filter(machine_id=machine_id).first()
    if machine is None:
        raise NotFound(f"Unknown machine '{machine_id}'")
    if not machine.is_active:
        raise Conflict(f"Machine '{machine_id}' is inactive")
    if not isinstance(error_code, str) or not isinstance(machine_model, str) or not isinstance(ward_id, str):
        raise ValidationFailed("text fields must be strings")
    reading = SensorReading.objects.create(
        machine_id=machine_id,
        machine_model=machine_model,
        ward_id=ward_id,
        vibration_mm_s=_number(vibration_mm_s, "vibration_mm_s"),
        temperature_c=_number(temperature_c, "temperature_c"),
        pressure_kpa=_number(pressure_kpa, "pressure_kpa"),
        error_code=error_code,
        source=source,
        timestamp=timestamp or timezone.now(),
    )
    return reading


def get_readings(machine_id: str, start: Optional[datetime] = None, end: Optional[datetime] = None,
                 limit: int = 2000, downsample: int = 1) -> list[SensorReading]:
    """Read chronological telemetry, optionally returning every Nth sample."""
    if limit < 1 or downsample < 1:
        raise ValidationFailed("limit and downsample must be positive")
    if not NetworkEquipment.objects.filter(machine_id=machine_id.strip()).exists():
        raise NotFound(f"Unknown machine '{machine_id}'")
    query = SensorReading.objects.filter(machine_id=machine_id.strip()).order_by("-timestamp")
    if start:
        query = query.filter(timestamp__gte=start)
    if end:
        query = query.filter(timestamp__lte=end)
    rows = list(query[:limit])
    rows.reverse()
    return rows[::downsample]


def latest_reading(machine_id: str) -> Optional[SensorReading]:
    if not NetworkEquipment.objects.filter(machine_id=machine_id.strip()).exists():
        raise NotFound(f"Unknown machine '{machine_id}'")
    return SensorReading.objects.filter(machine_id=machine_id.strip()).first()


def connection_status(machine_id: str) -> str:
    """LIVE for device data, SIMULATED for simulated data, then STALE/UNAVAILABLE."""
    latest = latest_reading(machine_id)
    if latest is None:
        return "UNAVAILABLE"
    age = (timezone.now() - latest.timestamp).total_seconds()
    if age > STALE_AFTER_SECONDS:
        return "STALE"
    return "SIMULATED" if getattr(latest, "source", "device") == "simulated" else "LIVE"
