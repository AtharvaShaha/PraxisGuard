"""Heuristic machine risk scoring."""

import math
from typing import Any

from django.conf import settings
from django.utils import timezone

from core_db.models import AgentLog, AgentName, Severity

from .errors import ValidationFailed
from .telemetry import get_readings

POF_WARNING, POF_CRITICAL, POF_EMERGENCY = 0.70, 0.85, 0.95


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def score_machine(machine_id: str, window_minutes: int = 30) -> dict[str, Any]:
    rows = get_readings(machine_id, start=timezone.now() - __import__("datetime").timedelta(minutes=window_minutes))
    if not rows:
        raise ValidationFailed(f"No telemetry found for machine '{machine_id}'")
    thresholds = {
        "vibration_mm_s": (2.0, 7.1),
        "temperature_c": (40.0, 75.0),
        "pressure_kpa": (2.5, 5.0),
    }
    thresholds.update(getattr(settings, "PRAXIS_THRESHOLDS", {}))
    def mean(name: str) -> float:
        return sum(float(getattr(row, name)) for row in rows) / len(rows)
    def stress(value: float, name: str) -> float:
        normal, critical = thresholds[name]
        return _clamp((value - normal) / (critical - normal))
    half = len(rows) // 2 or 1
    recent, early = rows[-half:], rows[:half]
    signals = {
        "vibration": stress(mean_from(recent, "vibration_mm_s"), "vibration_mm_s"),
        "temperature": stress(mean_from(recent, "temperature_c"), "temperature_c"),
        "pressure_spike": stress(max(float(r.pressure_kpa) for r in rows), "pressure_kpa"),
        "error_codes": _clamp(sum(bool(r.error_code) for r in rows) / len(rows) * 2),
    }
    trend = 0.10 * _clamp((mean_from(recent, "vibration_mm_s") - mean_from(early, "vibration_mm_s")) / (thresholds["vibration_mm_s"][1] - thresholds["vibration_mm_s"][0]))
    composite = 0.35 * signals["vibration"] + 0.30 * signals["temperature"] + 0.15 * signals["pressure_spike"] + 0.20 * signals["error_codes"] + trend
    pof = round(1.0 / (1.0 + math.exp(-8.0 * (composite - 0.5))), 4)
    severity = Severity.EMERGENCY if pof >= POF_EMERGENCY else Severity.CRITICAL if pof >= POF_CRITICAL else Severity.WARNING if pof >= POF_WARNING else Severity.NORMAL
    return {"pof_72h": pof, "severity": severity, "method": "heuristic", "inputs": {"window_minutes": window_minutes, "samples": len(rows), "signals": signals, "trend_bonus": round(trend, 3)}}


def mean_from(rows: list[Any], name: str) -> float:
    return sum(float(getattr(row, name)) for row in rows) / len(rows)


def latest_risk(machine_id: str) -> dict[str, Any] | None:
    row = AgentLog.objects.filter(machine_id=machine_id, action_type="POF_ASSESSMENT").first()
    return {"pof_72h": row.risk_score, "severity": row.status, "timestamp": row.timestamp.isoformat()} if row else None
