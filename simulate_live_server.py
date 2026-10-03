import os
import sys
import django
import csv
import random
import time
from pathlib import Path

# Setup Django settings - add hackathon_core to path
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hackathon_core'))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'hackathon_core.settings')
django.setup()

from core_db.models import SensorReading

CSV_PATH = Path(__file__).resolve().parent / "live_sensor_stream.csv"
CSV_FIELDS = ["timestamp", "machine_id", "machine_model", "ward_id", "vibration_mm_s", "temperature_c", "pressure_kpa", "error_code"]


def append_csv(vibration: float, temperature: float, pressure: float, error_code: str) -> None:
    """Keep the local telemetry feed compatible with the dashboard and agents."""
    needs_header = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
    if not needs_header:
        with CSV_PATH.open(newline="") as existing:
            reader = csv.DictReader(existing)
            if reader.fieldnames != CSV_FIELDS:
                legacy_rows = list(reader)
                migrated_rows = [{
                    "timestamp": legacy.get("timestamp", ""),
                    "machine_id": legacy.get("machine_id", ""),
                    "machine_model": legacy.get("machine_model", ""),
                    "ward_id": legacy.get("ward_id", ""),
                    "vibration_mm_s": legacy.get("vibration_mm_s", legacy.get("vibration", 0)),
                    "temperature_c": legacy.get("temperature_c", legacy.get("temperature", 0)),
                    "pressure_kpa": legacy.get("pressure_kpa", legacy.get("pressure", 0)),
                    "error_code": legacy.get("error_code", ""),
                } for legacy in legacy_rows]
                for attempt in range(5):
                    try:
                        with CSV_PATH.open("w", newline="") as migrated:
                            writer = csv.DictWriter(migrated, fieldnames=CSV_FIELDS)
                            writer.writeheader()
                            writer.writerows(migrated_rows)
                        break
                    except PermissionError:
                        if attempt == 4:
                            raise
                        time.sleep(0.1)
    with CSV_PATH.open("a", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=CSV_FIELDS)
        if needs_header:
            writer.writeheader()
        writer.writerow({
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "machine_id": "VENT-ICU-01",
            "machine_model": "VentPro-V500",
            "ward_id": "ICU-A",
            "vibration_mm_s": f"{vibration:.3f}",
            "temperature_c": f"{temperature:.3f}",
            "pressure_kpa": f"{pressure:.3f}",
            "error_code": error_code,
        })

def simulate():
    print("LIVE DATA STREAMING... (Ctrl+C to stop)")
    print("Generating HIGH vibration/temperature values to trigger alerts!")
    count = 0
    random.seed(42)
    while True:
        vib = random.uniform(6.0, 8.5)
        temp = random.uniform(68.0, 82.0)
        pressure = random.uniform(4.0, 5.8)
        
        error_code = 'E-BLOWER-STALL' if count % 5 == 4 else ''
        append_csv(vib, temp, pressure, error_code)
        from hackathon_core.core_db.services.telemetry import ingest_reading
        ingest_reading(
            machine_id='VENT-ICU-01',
            machine_model='VentPro-V500',
            ward_id='ICU-A',
            vibration_mm_s=vib,
            temperature_c=temp,
            pressure_kpa=pressure,
            error_code=error_code,
            source="simulated",
        )
        print(f"Reading: Vib={vib:.1f}, Temp={temp:.1f}, Pressure={pressure:.1f} - Saved to CSV + DB", flush=True)
        count += 1
        time.sleep(2)

if __name__ == "__main__":
    simulate()