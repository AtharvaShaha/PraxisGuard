"""Machine registry queries."""

from typing import Any, Optional

from django.core.paginator import Paginator
from django.db.models import OuterRef, Subquery

from core_db.models import NetworkEquipment, SensorReading

from .errors import NotFound


def _machine_payload(machine: NetworkEquipment) -> dict[str, Any]:
    latest = getattr(machine, "_latest_reading", None)
    if latest is None and getattr(machine, "_latest_timestamp", None) is not None:
        latest = type("Latest", (), {
            "vibration_mm_s": machine._latest_vibration,
            "temperature_c": machine._latest_temperature,
            "pressure_kpa": machine._latest_pressure,
            "error_code": machine._latest_error or "",
            "timestamp": machine._latest_timestamp,
            "machine_model": machine._latest_model or "",
            "ward_id": machine._latest_ward or "",
        })()
    return {
        "machine_id": machine.machine_id,
        "machine_type": machine.machine_type,
        "model_name": machine.model_name,
        "status": machine.status,
        "is_certified": machine.is_certified,
        "is_active": machine.is_active,
        "category": machine.category,
        "ward_id": machine.ward_id or (latest.ward_id if latest else ""),
        "hospital": {"hospital_id": machine.node.hospital_id, "name": machine.node.name, "city": machine.node.city},
        "latest_reading": {
            "vibration_mm_s": latest.vibration_mm_s,
            "temperature_c": latest.temperature_c,
            "pressure_kpa": latest.pressure_kpa,
            "error_code": latest.error_code,
            "timestamp": latest.timestamp.isoformat(),
        } if latest else None,
    }


def _machine_query():
    latest = SensorReading.objects.filter(machine_id=OuterRef("machine_id")).order_by("-timestamp")
    return NetworkEquipment.objects.select_related("node").annotate(
        _latest_vibration=Subquery(latest.values("vibration_mm_s")[:1]),
        _latest_temperature=Subquery(latest.values("temperature_c")[:1]),
        _latest_pressure=Subquery(latest.values("pressure_kpa")[:1]),
        _latest_error=Subquery(latest.values("error_code")[:1]),
        _latest_timestamp=Subquery(latest.values("timestamp")[:1]),
        _latest_model=Subquery(latest.values("machine_model")[:1]),
        _latest_ward=Subquery(latest.values("ward_id")[:1]),
    )


def list_machines(
    search: str = "",
    category: str = "",
    hospital: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    """Return one-page machine registry data without per-machine hospital queries."""
    if page < 1 or page_size < 1:
        raise ValueError("page and page_size must be positive")
    query = _machine_query().order_by("machine_id")
    if search.strip():
        query = query.filter(machine_id__icontains=search.strip())
    if category.strip():
        query = query.filter(category__iexact=category.strip())
    if hospital.strip():
        query = query.filter(node__hospital_id__iexact=hospital.strip())
    if status.strip():
        query = query.filter(status__iexact=status.strip())
    paginator = Paginator(query, page_size)
    current = paginator.get_page(page)
    return {
        "results": [_machine_payload(machine) for machine in current.object_list],
        "page": current.number,
        "page_size": page_size,
        "pages": paginator.num_pages,
        "total": paginator.count,
    }


def get_machine(machine_id: str) -> dict[str, Any]:
    """Return a registered machine or raise :class:`NotFound`."""
    machine = _machine_query().filter(machine_id=machine_id.strip()).first()
    if machine is None:
        raise NotFound(f"Unknown machine '{machine_id}'")
    return _machine_payload(machine)
