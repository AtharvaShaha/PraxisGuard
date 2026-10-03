"""Predictive maintenance helper (PoF estimator) for PraxisGuard."""

import os
import sys

import django

from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "hackathon_core"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.settings")
django.setup()

from core_db.models import SensorReading


def compute_pof_from_values(vibration: float, temperature: float, vib_thresh=80.0, temp_thresh=90.0) -> float:
    """Compute a simple PoF (0..1) from latest vibration and temperature readings.

    This uses a weighted normalized exceedance heuristic. It's intentionally simple
    so the system is interpretable in the MVP.
    """
    vib_score = max(0.0, (vibration - vib_thresh) / max(1.0, (200 - vib_thresh)))
    temp_score = max(0.0, (temperature - temp_thresh) / max(1.0, (200 - temp_thresh)))
    pof = min(1.0, 0.7 * vib_score + 0.3 * temp_score)
    return round(float(pof), 3)


def compute_pof_for_machine(machine_id: str, csv_path: str = "", window: int = 5,
                           vib_thresh: float = 80.0, temp_thresh: float = 90.0) -> dict:
    """Read the last `window` database rows for `machine_id` and return PoF and metadata.

    Returns a dict: { 'machine_id', 'pof', 'latest', 'window_count' }
    """
    rows = list(SensorReading.objects.filter(machine_id=machine_id).order_by("-timestamp")[:window])
    if not rows:
        return {'machine_id': machine_id, 'pof': 0.0, 'latest': None, 'window_count': 0}

    latest = rows[0]
    vib = float(latest.vibration_mm_s)
    temp = float(latest.temperature_c)
    pof = compute_pof_from_values(vib, temp, vib_thresh=vib_thresh, temp_thresh=temp_thresh)

    return {
        'machine_id': machine_id,
        'pof': pof,
        'latest': {'timestamp': latest.timestamp.isoformat(), 'vibration': vib, 'temperature': temp},
        'window_count': len(rows),
    }


if __name__ == '__main__':
    # quick smoke test
    print(compute_pof_for_machine('MAC-101'))
