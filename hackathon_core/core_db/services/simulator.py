"""Deterministic, registry-backed telemetry simulation."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from django.conf import settings
from django.utils import timezone

from core_db.models import NetworkEquipment, SensorReading

from .telemetry import ingest_reading

SCENARIOS = ("healthy", "degrading", "critical", "intermittent", "offline")


@dataclass(frozen=True)
class MachineProfile:
    machine: NetworkEquipment
    scenario: str
    rng: random.Random
    sample_number: int = 0


def load_scenarios(path: str = "") -> dict[str, str]:
    """Load a machine-id-to-scenario mapping from JSON or the environment."""
    raw = ""
    if path:
        raw = Path(path).read_text(encoding="utf-8")
    else:
        raw = str(getattr(settings, "PRAXIS_SIMULATOR_SCENARIOS", "") or "")
    if not raw.strip():
        return {}
    try:
        config = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("Simulator scenarios must be a JSON object") from exc
    if not isinstance(config, dict):
        raise ValueError("Simulator scenarios must be a JSON object")
    invalid = {key: value for key, value in config.items() if value not in SCENARIOS}
    if invalid:
        raise ValueError(f"Invalid simulator scenarios: {invalid}")
    return {str(key): str(value) for key, value in config.items()}


def active_home_machines(machine_ids: Iterable[str] | None = None) -> list[NetworkEquipment]:
    """Return active equipment registered at the configured home hospital."""
    query = NetworkEquipment.objects.filter(
        node__hospital_id=getattr(settings, "PRAXIS_HOME_HOSPITAL_ID", "MH-HOME"),
        is_active=True,
    ).select_related("node").order_by("machine_id")
    if machine_ids is not None:
        requested = set(machine_ids)
        query = query.filter(machine_id__in=requested)
    return list(query)


def _scenario_for(machine_id: str, index: int, configured: dict[str, str]) -> str:
    return configured.get(machine_id, SCENARIOS[index % len(SCENARIOS)])


def build_profiles(
    machines: list[NetworkEquipment], seed: int, configured: dict[str, str]
) -> list[MachineProfile]:
    """Assign reproducible independent random streams and scenarios."""
    return [
        MachineProfile(machine, _scenario_for(machine.machine_id, index, configured),
                       random.Random(seed + index * 1009))
        for index, machine in enumerate(machines)
    ]


def _signal(profile: MachineProfile, sample_number: int) -> tuple[float, float, float, str]:
    """Generate plausible signals for a category and scenario."""
    category = profile.machine.category or profile.machine.machine_type
    baselines = {
        "ventilator": (1.0, 36.5, 4.0),
        "imaging": (0.35, 29.0, 1.2),
        "infusion_pump": (0.18, 32.0, 1.5),
        "patient_monitor": (0.12, 31.0, 1.0),
    }
    vibration, temperature, pressure = baselines.get(category, (0.5, 30.0, 2.0))
    scenario = profile.scenario
    if scenario == "degrading":
        progress = min(sample_number / 20.0, 1.0)
        vibration *= 1.0 + 3.0 * progress
        temperature += 8.0 * progress
        pressure += 0.8 * progress
    elif scenario == "critical":
        vibration *= 5.0
        temperature += 18.0
        pressure += 1.5
    elif scenario == "intermittent" and sample_number % 2:
        vibration *= 4.0
        temperature += 14.0
        pressure += 1.2
    noise = profile.rng.uniform
    vibration += noise(-0.12, 0.12)
    temperature += noise(-0.8, 0.8)
    pressure += noise(-0.12, 0.12)
    error_code = ""
    if scenario == "critical":
        error_code = "E-CRITICAL"
    elif scenario == "intermittent" and sample_number % 2:
        error_code = "E-INTERMITTENT"
    elif scenario == "degrading" and sample_number >= 12:
        error_code = "E-DEGRADING"
    return max(0.0, vibration), temperature, max(0.0, pressure), error_code


def emit_reading(profile: MachineProfile, sample_number: int) -> SensorReading | None:
    """Persist one sample through the telemetry service; offline stops after its first sample."""
    if profile.scenario == "offline" and sample_number > 0:
        return None
    vibration, temperature, pressure, error_code = _signal(profile, sample_number)
    return ingest_reading(
        machine_id=profile.machine.machine_id,
        machine_model=profile.machine.model_name,
        ward_id=profile.machine.ward_id,
        vibration_mm_s=vibration,
        temperature_c=temperature,
        pressure_kpa=pressure,
        error_code=error_code,
        source="simulated",
        timestamp=timezone.now(),
    )
