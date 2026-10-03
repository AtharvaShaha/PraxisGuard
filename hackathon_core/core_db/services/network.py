"""Network and backup operations, backed by the simulated integrations."""

from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core_db.models import HospitalNetworkNode, NetworkEquipment
from agents import mock_services as ext

from .errors import Conflict, NotFound, ValidationFailed
from .approval import ApprovalContext, require_active_context


def search_backup(machine_type: str, geo_radius_km: float = 50.0) -> list[Any]:
    try:
        return ext.search_network(machine_type, geo_radius_km)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc


def topology() -> list[dict[str, Any]]:
    nodes = HospitalNetworkNode.objects.prefetch_related("equipment").order_by("hospital_id")
    return [{"hospital_id": node.hospital_id, "name": node.name, "city": node.city,
             "latitude": node.latitude, "longitude": node.longitude, "api_status": node.api_status,
             "is_home": node.is_home,
             "equipment": [{"machine_id": item.machine_id, "machine_type": item.machine_type,
                            "model_name": item.model_name, "status": item.status,
                            "is_certified": item.is_certified} for item in node.equipment.all()]} for node in nodes]


def reserve_backup(hospital_id: str, machine_id: str, for_machine_id: str = "",
                   *, approval_context: ApprovalContext) -> dict[str, Any]:
    require_active_context(approval_context)
    with transaction.atomic():
        equipment = NetworkEquipment.objects.select_for_update().select_related("node").filter(
            machine_id=machine_id, node__hospital_id=hospital_id).first()
        if equipment is None:
            raise NotFound(f"Machine '{machine_id}' not found at hospital '{hospital_id}'")
        if equipment.node.is_home:
            raise Conflict(f"{machine_id} is part of the home fleet and cannot be reserved as backup")
        if not equipment.is_active:
            raise Conflict(f"{machine_id} is inactive")
        if equipment.status != NetworkEquipment.Status.AVAILABLE or not equipment.is_certified:
            raise Conflict(f"{machine_id} is {equipment.status} / certified={equipment.is_certified}")
        equipment.status, equipment.reserved_for, equipment.reserved_at = NetworkEquipment.Status.RESERVED, for_machine_id, timezone.now()
        equipment.save(update_fields=["status", "reserved_for", "reserved_at"])
    return {"ok": True, "simulated": True, "provider": "simulated-hospital-network",
            "hospital_id": hospital_id, "machine_id": machine_id, "hospital_name": equipment.node.name}


def dispatch_courier(origin: str, destination: str, priority: str = "EMERGENCY", *,
                     approval_context: ApprovalContext) -> dict[str, Any]:
    require_active_context(approval_context)
    try:
        job = ext.courier_dispatch(origin, destination, priority)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    return {"ok": True, **vars(job), "simulated": True, "provider": "simulated-courier"}


def schedule_sterilization(machine_id: str, *, approval_context: ApprovalContext) -> dict[str, Any]:
    require_active_context(approval_context)
    try:
        job = ext.sterilization_job(machine_id)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    NetworkEquipment.objects.filter(machine_id=machine_id).update(last_sterilized_at=job.completes_at)
    return {"ok": True, **vars(job), "simulated": True, "provider": "simulated-sterilization"}
