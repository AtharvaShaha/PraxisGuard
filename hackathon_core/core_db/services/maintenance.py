"""Maintenance, inventory, ordering, and technician domain operations."""

import json
import uuid
from datetime import timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone

from core_db.models import AgentLog, AgentName, MaintenanceTicket, PartOrder, SparePartInventory, TechnicianSchedule
from agents import mock_services as ext

from .errors import Conflict, NotFound, ValidationFailed
from .approval import ApprovalContext, require_active_context

URGENCY_SLA_HOURS = {"ROUTINE": 48, "URGENT": 24, "CRITICAL": 6}


def _model(machine_id: str) -> str:
    from .registry import get_machine
    machine = get_machine(machine_id)
    return machine["model_name"] or "VentPro-V500"


def _ticket(machine_id: str) -> MaintenanceTicket:
    current = MaintenanceTicket.objects.filter(machine_id=machine_id, status__in=["OPEN", "IN_PROGRESS"]).first()
    if current:
        return current
    return MaintenanceTicket.objects.create(ticket_id=f"MT-{uuid.uuid4().hex[:8].upper()}", machine_id=machine_id)


def check_parts_inventory(machine_model: str, part_sku: str) -> dict[str, Any]:
    part = SparePartInventory.objects.filter(machine_model__iexact=machine_model.strip(), part_sku__iexact=part_sku.strip()).first()
    if not part:
        return {"ok": True, "found": False, "action_hint": "ORDER", "note": "SKU not in local inventory"}
    return {"ok": True, "found": True, "part_sku": part.part_sku, "part_name": part.part_name,
            "quantity_on_hand": part.quantity_on_hand, "in_stock": part.quantity_on_hand > 0,
            "preferred_supplier_id": part.preferred_supplier_id, "unit_cost": part.unit_cost,
            "warehouse_location": part.warehouse_location,
            "action_hint": "USE_STOCK" if part.quantity_on_hand > 0 else "ORDER"}


def order_replacement_part(part_sku: str, supplier_id: str, machine_id: str = "", quantity: int = 1,
                           *, approval_context: ApprovalContext) -> dict[str, Any]:
    require_active_context(approval_context)
    if quantity < 1:
        raise ValidationFailed("quantity must be >= 1")
    if machine_id:
        existing = PartOrder.objects.filter(part_sku=part_sku, machine_id=machine_id, status__in=["ORDERED", "IN_TRANSIT"]).first()
        if existing:
            return {"ok": True, "duplicate": True, "order_id": existing.order_id, "eta": existing.eta, "status": existing.status}
    try:
        quote = ext.supplier_place_order(part_sku, supplier_id, quantity)
    except ValueError as exc:
        raise ValidationFailed(str(exc)) from exc
    with transaction.atomic():
        order = PartOrder.objects.create(order_id=quote.order_id, part_sku=quote.part_sku, supplier_id=quote.supplier_id,
                                         machine_id=machine_id, quantity=quote.quantity, unit_cost=quote.unit_cost,
                                         status=PartOrder.Status.IN_TRANSIT, eta=quote.eta)
        if machine_id:
            ticket = _ticket(machine_id)
            ticket.part_order = order
            ticket.save(update_fields=["part_order", "updated_at"])
    return {"ok": True, "duplicate": False, "provider": "simulated-supplier",
            "order_id": order.order_id, "supplier_id": quote.supplier_id,
            "unit_cost": quote.unit_cost, "lead_time_hours": quote.lead_time_hours, "eta": quote.eta}


def schedule_certified_technician(machine_id: str, urgency_level: str, *,
                                  approval_context: ApprovalContext) -> dict[str, Any]:
    require_active_context(approval_context)
    urgency = urgency_level.strip().upper()
    if urgency not in URGENCY_SLA_HOURS:
        raise ValidationFailed(f"urgency_level must be one of {sorted(URGENCY_SLA_HOURS)}")
    model = _model(machine_id).lower()
    now = timezone.now()
    deadline = now + timedelta(hours=URGENCY_SLA_HOURS[urgency])
    candidates = [s for s in TechnicianSchedule.objects.filter(is_booked=False, slot_start__gte=now).order_by("slot_start")[:50]
                  if model in [str(c).lower() for c in s.certifications]]
    for candidate in candidates:
        with transaction.atomic():
            slot = TechnicianSchedule.objects.select_for_update().get(pk=candidate.pk)
            if slot.is_booked:
                continue
            slot.is_booked, slot.booked_for_machine, slot.urgency, slot.booked_at = True, machine_id, urgency, now
            slot.save()
            ticket = _ticket(machine_id)
            ticket.technician_slot = slot
            ticket.save(update_fields=["technician_slot", "updated_at"])
        return {"ok": True, "provider": "internal-technician-scheduler", "technician_id": slot.technician_id, "technician_name": slot.technician_name,
                "slot_start": slot.slot_start, "slot_end": slot.slot_end, "ticket_id": ticket.ticket_id,
                "urgency": urgency, "within_sla": slot.slot_start <= deadline}
    return {"ok": False, "error": f"No free technician certified for '{model}'", "retryable": False}


def negotiate_patient_slot(ward_id: str, bed_id: str, machine_id: str = "",
                           *, approval_context: ApprovalContext) -> dict[str, Any]:
    require_active_context(approval_context)
    ticket = _ticket(machine_id) if machine_id else None
    target = ticket.technician_slot.slot_start if ticket and ticket.technician_slot else None
    slot = ext.find_low_census_window(ward_id, bed_id, target)
    if ticket:
        ticket.ward_id, ticket.bed_id = ward_id, bed_id
        ticket.patient_window_start, ticket.patient_window_end = slot.window_start, slot.window_end
        ticket.save(update_fields=["ward_id", "bed_id", "patient_window_start", "patient_window_end", "updated_at"])
    return {"ok": True, "provider": "simulated-patient-scheduling", "window_start": slot.window_start, "window_end": slot.window_end,
            "expected_patients_displaced": slot.expected_patients_displaced, "swing_bed_id": slot.swing_bed_id}


def list_tickets(machine_id: str = "", limit: int = 100) -> list[MaintenanceTicket]:
    query = MaintenanceTicket.objects.select_related("technician_slot", "part_order").order_by("-created_at")
    if machine_id:
        query = query.filter(machine_id=machine_id.strip())
    return list(query[:limit])


def list_parts(machine_model: str = "", limit: int = 100) -> list[SparePartInventory]:
    """List inventory rows, optionally scoped to a machine model."""
    query = SparePartInventory.objects.all().order_by("machine_model", "part_sku")
    if machine_model:
        query = query.filter(machine_model__iexact=machine_model.strip())
    return list(query[:limit])


def list_orders(machine_id: str = "", limit: int = 100) -> list[PartOrder]:
    """List replacement-part orders."""
    query = PartOrder.objects.all().order_by("-created_at")
    if machine_id:
        query = query.filter(machine_id=machine_id.strip())
    return list(query[:limit])


def list_technician_slots(machine_id: str = "", limit: int = 100) -> list[TechnicianSchedule]:
    """List technician slots, optionally for a booked machine."""
    query = TechnicianSchedule.objects.all().order_by("slot_start")
    if machine_id:
        query = query.filter(booked_for_machine=machine_id.strip())
    return list(query[:limit])
