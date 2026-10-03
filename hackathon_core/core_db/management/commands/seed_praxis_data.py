"""Seed deterministic demo data: hospital network, spare parts, technician calendar.

    python manage.py seed_praxis_data            # idempotent upsert
    python manage.py seed_praxis_data --reset    # also clear orders/tickets/bookings (pre-demo)
"""
from datetime import timedelta
from typing import Any, Dict, List, Tuple

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from core_db.models import (
    HospitalNetworkNode,
    MaintenanceTicket,
    NetworkEquipment,
    PartOrder,
    SparePartInventory,
    TechnicianSchedule,
    SensorReading,
)
from core_db.services.telemetry import ingest_reading

HOSPITALS: List[Dict[str, Any]] = [
    {"hospital_id": "MH-HOME", "name": "Metro General Hospital", "city": "Metro", "latitude": 19.0760,
     "longitude": 72.8777, "is_home": True, "is_affiliated": False},
    {"hospital_id": "MH-NORTH", "name": "Riverside Medical Center", "city": "Metro", "latitude": 19.1197,
     "longitude": 72.8468},
    {"hospital_id": "MH-EAST", "name": "Lakeview Regional Hospital", "city": "Metro", "latitude": 19.1136,
     "longitude": 72.9005, "api_status": "DEGRADED"},
    {"hospital_id": "MH-SOUTH", "name": "St. Aurelia Hospital", "city": "Metro", "latitude": 18.9220,
     "longitude": 72.8347},
    {"hospital_id": "MH-FAR", "name": "Highland Community Hospital", "city": "Hillside", "latitude": 18.5204,
     "longitude": 73.8567},
    {"hospital_id": "MH-OFFLINE", "name": "Harbor Clinic", "city": "Metro", "latitude": 19.0330,
     "longitude": 72.8570, "api_status": "OFFLINE"},
]

# (hospital_id, machine_id, status, is_certified, category, ward_id)
EQUIPMENT: List[Tuple[str, str, str, bool, str, str]] = [
    ("MH-HOME", "VENT-ICU-01", "IN_USE", True, "ventilator", "ICU-A"),
    ("MH-HOME", "VENT-ICU-02", "AVAILABLE", True, "ventilator", "ICU-B"),
    ("MH-HOME", "IMG-RAD-01", "AVAILABLE", True, "imaging", "RAD-A"),
    ("MH-HOME", "IMG-RAD-02", "AVAILABLE", True, "imaging", "RAD-B"),
    ("MH-HOME", "INF-ICU-01", "AVAILABLE", True, "infusion_pump", "ICU-A"),
    ("MH-HOME", "INF-WARD-01", "AVAILABLE", True, "infusion_pump", "WARD-A"),
    ("MH-HOME", "MON-ICU-01", "AVAILABLE", True, "patient_monitor", "ICU-B"),
    ("MH-HOME", "MON-WARD-01", "AVAILABLE", True, "patient_monitor", "WARD-A"),
    ("MH-NORTH", "VENT-N-01", "AVAILABLE", True, "ventilator", ""),
    ("MH-NORTH", "VENT-N-02", "IN_USE", True, "ventilator", ""),
    ("MH-EAST", "VENT-E-01", "AVAILABLE", True, "ventilator", ""),
    ("MH-SOUTH", "VENT-S-01", "AVAILABLE", True, "ventilator", ""),
    ("MH-SOUTH", "VENT-S-02", "AVAILABLE", False, "ventilator", ""),  # uncertified: must be skipped
    ("MH-FAR", "VENT-F-01", "AVAILABLE", True, "ventilator", ""),
    ("MH-OFFLINE", "VENT-X-01", "AVAILABLE", True, "ventilator", ""),  # API offline: must be skipped
]

# (sku, name, qty, threshold, unit_cost, supplier)
PARTS: List[Tuple[str, str, int, int, str, str]] = [
    ("VP5-BRG-01", "Motor bearing set", 3, 1, "145.00", "SUP-MEDPARTS"),
    ("VP5-BLW-02", "Blower assembly", 0, 1, "620.00", "SUP-BIOTECH"),  # out of stock -> triggers ordering
    ("VP5-TMP-03", "Thermal sensor", 5, 2, "38.50", "SUP-MEDPARTS"),
    ("VP5-FLW-04", "Flow sensor", 0, 1, "210.00", "SUP-GLOBALMED"),
]

TECHNICIANS = [
    ("TECH-101", "Anita Rao", ["VentPro-V500", "InfusionPlus-200"]),
    ("TECH-102", "Marcus Lee", ["VentPro-V500"]),
    ("TECH-103", "Priya Nair", ["MonitorX-9"]),  # not certified for ventilators
]
SLOT_HOURS = (8, 11, 14, 17)


class Command(BaseCommand):
    help = "Seed PraxisGuard demo data (hospital network, parts, technician calendar)."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--reset", action="store_true", help="Clear orders, tickets and bookings first.")

    @transaction.atomic
    def handle(self, *args: Any, **opts: Any) -> None:
        if opts["reset"]:
            PartOrder.objects.all().delete()
            MaintenanceTicket.objects.all().delete()
            TechnicianSchedule.objects.update(
                is_booked=False, booked_for_machine="", urgency="", booked_at=None
            )
            NetworkEquipment.objects.update(reserved_for="", reserved_at=None)

        nodes: Dict[str, HospitalNetworkNode] = {}
        for h in HOSPITALS:
            hid = h["hospital_id"]
            nodes[hid], _ = HospitalNetworkNode.objects.update_or_create(
                hospital_id=hid, defaults={k: v for k, v in h.items() if k != "hospital_id"}
            )

        for hid, mid, status, certified, category, ward_id in EQUIPMENT:
            NetworkEquipment.objects.update_or_create(
                machine_id=mid,
                defaults={"node": nodes[hid], "machine_type": category, "model_name": "VentPro-V500",
                          "status": status, "is_certified": certified, "category": category,
                          "ward_id": ward_id, "is_active": True,
                          "registered_source": NetworkEquipment.RegisteredSource.SEED},
            )

        for sku, name, qty, thr, cost, supplier in PARTS:
            SparePartInventory.objects.update_or_create(
                machine_model="VentPro-V500", part_sku=sku,
                defaults={"part_name": name, "quantity_on_hand": qty, "reorder_threshold": thr,
                          "unit_cost": cost, "preferred_supplier_id": supplier, "warehouse_location": "BioMed-Store-1"},
            )

        today = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
        created = 0
        for tid, name, certs in TECHNICIANS:
            for day in range(3):
                for hour in SLOT_HOURS:
                    start = today + timedelta(days=day, hours=hour)
                    _, new = TechnicianSchedule.objects.get_or_create(
                        technician_id=tid, slot_start=start,
                        defaults={"technician_name": name, "certifications": certs,
                                  "slot_end": start + timedelta(hours=2)},
                    )
                    created += int(new)

        # Keep the primary demo machine usable before the live simulator starts.
        # Do not delete existing telemetry: repeated seed runs must preserve history.
        if not SensorReading.objects.filter(machine_id="VENT-ICU-01").exists():
            for offset in range(12):
                ingest_reading(
                    machine_id="VENT-ICU-01",
                    machine_model="VentPro-V500",
                    ward_id="ICU-A",
                    vibration_mm_s=6.2 + offset * 0.08,
                    temperature_c=70.0 + offset * 0.4,
                    pressure_kpa=4.2 + offset * 0.05,
                    error_code="E-BLOWER-STALL" if offset >= 9 else "",
                    source="simulated",
                    timestamp=timezone.now() - timedelta(minutes=11 - offset),
                )

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(HOSPITALS)} hospitals, {len(EQUIPMENT)} machines, {len(PARTS)} parts, "
            f"{created} new technician slots."
        ))