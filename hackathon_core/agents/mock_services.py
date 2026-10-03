"""Deterministic mock of the external world PraxisGuard talks to.

Everything here is a pure function of its inputs (SHA-256 derived "randomness"),
so demos and tests are reproducible. Swap these functions for real HTTP clients
later without touching tools.py.

Raises ValueError for bad input; tools.py turns that into a non-retryable error.
"""
import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from django.conf import settings
from django.utils import timezone

from core_db.models import HospitalNetworkNode, NetworkEquipment


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _h(*parts: object) -> int:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()
    return int(digest[:12], 16)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def home_node() -> HospitalNetworkNode:
    hospital_id = getattr(settings, "PRAXIS_HOME_HOSPITAL_ID", "MH-HOME")
    node = HospitalNetworkNode.objects.filter(hospital_id=hospital_id).first()
    if node is None:
        raise ValueError(
            f"Home hospital '{hospital_id}' not found. Run: python manage.py seed_praxis_data"
        )
    return node


# --------------------------------------------------------------------------- #
# Supplier API
# --------------------------------------------------------------------------- #
KNOWN_SUPPLIERS: Dict[str, Dict[str, float]] = {
    "SUP-MEDPARTS": {"lead_base_h": 24, "price_factor": 1.00},
    "SUP-BIOTECH": {"lead_base_h": 12, "price_factor": 1.35},  # express, premium price
    "SUP-GLOBALMED": {"lead_base_h": 48, "price_factor": 0.85},  # slow, cheap
}


@dataclass
class SupplierOrder:
    order_id: str
    part_sku: str
    supplier_id: str
    quantity: int
    unit_cost: float
    lead_time_hours: int
    eta: datetime


def supplier_place_order(part_sku: str, supplier_id: str, quantity: int = 1) -> SupplierOrder:
    supplier = KNOWN_SUPPLIERS.get(supplier_id.upper())
    if supplier is None:
        raise ValueError(
            f"Unknown supplier_id '{supplier_id}'. Valid: {sorted(KNOWN_SUPPLIERS)}"
        )
    if quantity < 1:
        raise ValueError("quantity must be >= 1")
    sid = supplier_id.upper()
    unit = round((50 + _h(part_sku) % 850) * supplier["price_factor"], 2)
    lead = int(supplier["lead_base_h"] + _h(part_sku, sid) % 6)
    return SupplierOrder(
        order_id=f"PO-{_h(part_sku, sid, timezone.now().isoformat()) % 10**8:08d}",
        part_sku=part_sku,
        supplier_id=sid,
        quantity=quantity,
        unit_cost=unit,
        lead_time_hours=lead,
        eta=timezone.now() + timedelta(hours=lead),
    )


# --------------------------------------------------------------------------- #
# Affiliated hospital network API
# --------------------------------------------------------------------------- #
@dataclass
class NetworkHit:
    hospital_id: str
    hospital_name: str
    distance_km: float
    api_status: str
    available_machines: List[str] = field(default_factory=list)
    est_transit_min: int = 0


def transit_minutes(distance_km: float, priority: str = "EMERGENCY") -> int:
    speed, overhead = {"EMERGENCY": (60.0, 8), "URGENT": (45.0, 15), "ROUTINE": (35.0, 30)}[priority]
    return int(round(overhead + distance_km / speed * 60))


def search_network(machine_type: str, geo_radius_km: float) -> List[NetworkHit]:
    """Find certified, available equipment at affiliated hospitals whose API is up."""
    if geo_radius_km <= 0:
        raise ValueError("geo_radius_km must be > 0")
    origin = home_node()
    hits: List[NetworkHit] = []
    nodes = HospitalNetworkNode.objects.filter(is_affiliated=True, is_home=False).exclude(
        api_status=HospitalNetworkNode.ApiStatus.OFFLINE
    )
    for node in nodes:
        dist = haversine_km(origin.latitude, origin.longitude, node.latitude, node.longitude)
        if dist > geo_radius_km:
            continue
        machines = list(
            NetworkEquipment.objects.filter(
                node=node,
                machine_type__iexact=machine_type,
                status=NetworkEquipment.Status.AVAILABLE,
                is_certified=True,
                is_active=True,
                node__is_home=False,
            ).values_list("machine_id", flat=True)
        )
        if machines:
            hits.append(
                NetworkHit(
                    hospital_id=node.hospital_id,
                    hospital_name=node.name,
                    distance_km=round(dist, 1),
                    api_status=node.api_status,
                    available_machines=machines,
                    est_transit_min=transit_minutes(dist),
                )
            )
    return sorted(hits, key=lambda h: h.distance_km)


# --------------------------------------------------------------------------- #
# Medical courier API
# --------------------------------------------------------------------------- #
@dataclass
class CourierDispatch:
    tracking_id: str
    origin: str
    destination: str
    priority: str
    distance_km: float
    eta_minutes: int
    eta: datetime


def courier_dispatch(origin_id: str, destination_id: str, priority: str = "EMERGENCY") -> CourierDispatch:
    priority = priority.upper()
    if priority not in ("EMERGENCY", "URGENT", "ROUTINE"):
        raise ValueError("priority must be EMERGENCY, URGENT or ROUTINE")
    nodes = {
        n.hospital_id: n
        for n in HospitalNetworkNode.objects.filter(hospital_id__in=[origin_id, destination_id])
    }
    for hid in (origin_id, destination_id):
        if hid not in nodes:
            raise ValueError(f"Unknown hospital_id '{hid}'")
    o, d = nodes[origin_id], nodes[destination_id]
    dist = haversine_km(o.latitude, o.longitude, d.latitude, d.longitude)
    mins = transit_minutes(dist, priority)
    return CourierDispatch(
        tracking_id=f"CR-{_h(origin_id, destination_id, timezone.now().isoformat()) % 10**7:07d}",
        origin=origin_id,
        destination=destination_id,
        priority=priority,
        distance_km=round(dist, 1),
        eta_minutes=mins,
        eta=timezone.now() + timedelta(minutes=mins),
    )


# --------------------------------------------------------------------------- #
# Sterilization service
# --------------------------------------------------------------------------- #
@dataclass
class SterilizationJob:
    protocol_id: str
    machine_id: str
    steps: List[str]
    duration_min: int
    completes_at: datetime


def sterilization_job(machine_id: str) -> SterilizationJob:
    if not machine_id.strip():
        raise ValueError("machine_id is required")
    return SterilizationJob(
        protocol_id=f"STER-{_h(machine_id, timezone.now().date()) % 10**6:06d}",
        machine_id=machine_id,
        steps=["disconnect_patient_circuit", "uv_c_chamber_cycle", "validated_flow_test", "tag_ready"],
        duration_min=45,
        completes_at=timezone.now() + timedelta(minutes=45),
    )


# --------------------------------------------------------------------------- #
# Hospital patient-scheduling system
# --------------------------------------------------------------------------- #
@dataclass
class PatientSlot:
    ward_id: str
    bed_id: str
    window_start: datetime
    window_end: datetime
    expected_patients_displaced: int
    swing_bed_id: Optional[str]


def find_low_census_window(
    ward_id: str, bed_id: str, target_start: Optional[datetime] = None, duration_h: int = 2
) -> PatientSlot:
    """Pick the least disruptive window within 4h before `target_start` (default: now + 2h)."""
    if not ward_id.strip() or not bed_id.strip():
        raise ValueError("ward_id and bed_id are required")
    now = timezone.now().replace(minute=0, second=0, microsecond=0)
    target = (target_start or now + timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    candidates = [target - timedelta(hours=k) for k in range(0, 5) if target - timedelta(hours=k) >= now]
    if not candidates:
        candidates = [now + timedelta(hours=1)]
    # lower census score == less disruption; deterministic per (ward, bed, hour)
    best = min(candidates, key=lambda t: (_h(ward_id, bed_id, t.isoformat()) % 100, t))
    displaced = _h(ward_id, bed_id, best.isoformat(), "n") % 3  # 0..2
    return PatientSlot(
        ward_id=ward_id,
        bed_id=bed_id,
        window_start=best,
        window_end=best + timedelta(hours=duration_h),
        expected_patients_displaced=displaced,
        swing_bed_id=f"{ward_id}-SWING-{1 + _h(ward_id, bed_id) % 4}" if displaced else None,
    )
