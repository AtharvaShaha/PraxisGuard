"""Maintenance-ticket lifecycle operations."""

import uuid
from typing import Any

from django.db import IntegrityError, transaction

from core_db.models import AgentLog, AgentName, MaintenanceTicket, NetworkEquipment

from .errors import Conflict, NotFound, ValidationFailed
from .risk import score_machine
from .telemetry import connection_status


def _payload(ticket: MaintenanceTicket) -> dict[str, Any]:
    return {
        "ticket_id": ticket.ticket_id,
        "machine_id": ticket.machine_id,
        "severity": ticket.severity,
        "pof": ticket.pof,
        "status": ticket.status,
        "allowed_next_states": ticket.allowed_next_states,
        "ward_id": ticket.ward_id,
        "notes": ticket.notes,
        "reassessment": {
            "before_pof": ticket.reassessment_before_pof,
            "after_pof": ticket.reassessment_after_pof,
            "possible": ticket.reassessment_possible,
            "note": ticket.reassessment_note,
        },
        "created_at": ticket.created_at.isoformat(),
        "updated_at": ticket.updated_at.isoformat(),
        "technician": ticket.technician_slot.technician_name if ticket.technician_slot else None,
        "part_order": ticket.part_order.order_id if ticket.part_order else None,
    }


def _write_log(machine_id: str, action_type: str, actor: str, reason: str, ticket: MaintenanceTicket) -> None:
    AgentLog.objects.create(
        machine_id=machine_id,
        agent_name=AgentName.SYSTEM,
        action_type=action_type,
        status=ticket.status,
        risk_score=ticket.pof,
        recommendation=reason,
        details={"actor": actor, "reason": reason, "ticket_id": ticket.ticket_id},
    )


def create_ticket(
    machine_id: str,
    *,
    actor: str = "system",
    reason: str = "",
    severity: str = "WARNING",
    pof: float = 0.0,
) -> MaintenanceTicket:
    """Create or return the open ticket for an active registered machine."""
    machine_id = machine_id.strip()
    machine = NetworkEquipment.objects.filter(machine_id=machine_id).first()
    if machine is None:
        raise NotFound(f"Unknown machine '{machine_id}'")
    if not machine.is_active:
        raise Conflict(f"Machine '{machine_id}' is inactive")
    with transaction.atomic():
        existing = MaintenanceTicket.objects.select_for_update().filter(
            machine_id=machine_id, status__in=[MaintenanceTicket.Status.OPEN, MaintenanceTicket.Status.IN_PROGRESS]
        ).first()
        if existing:
            return existing
        try:
            with transaction.atomic():
                ticket = MaintenanceTicket.objects.create(
                    ticket_id=f"MT-{uuid.uuid4().hex[:8].upper()}",
                    machine_id=machine_id,
                    severity=severity,
                    pof=pof,
                )
        except IntegrityError:
            ticket = MaintenanceTicket.objects.get(
                machine_id=machine_id, status__in=[MaintenanceTicket.Status.OPEN, MaintenanceTicket.Status.IN_PROGRESS]
            )
            return ticket
        _write_log(machine_id, "TICKET_CREATED", actor, reason, ticket)
        return ticket


def get_ticket(ticket_id: str) -> MaintenanceTicket:
    try:
        return MaintenanceTicket.objects.select_related("technician_slot", "part_order").get(ticket_id=ticket_id.strip())
    except MaintenanceTicket.DoesNotExist as exc:
        raise NotFound(f"Unknown ticket '{ticket_id}'") from exc


def list_tickets(machine_id: str = "", limit: int = 100) -> list[MaintenanceTicket]:
    if limit < 1:
        raise ValidationFailed("limit must be positive")
    query = MaintenanceTicket.objects.select_related("technician_slot", "part_order").order_by("-created_at")
    if machine_id.strip():
        query = query.filter(machine_id=machine_id.strip())
    return list(query[:limit])


def transition_ticket(
    ticket_id: str,
    new_status: str,
    *,
    actor: str = "system",
    reason: str = "",
    operator_note: str = "",
) -> MaintenanceTicket:
    """Apply one server-side lifecycle transition atomically."""
    new_status = new_status.strip().upper()
    with transaction.atomic():
        try:
            ticket = MaintenanceTicket.objects.select_for_update().get(ticket_id=ticket_id.strip())
        except MaintenanceTicket.DoesNotExist as exc:
            raise NotFound(f"Unknown ticket '{ticket_id}'") from exc
        if new_status not in ticket.allowed_next_states:
            raise Conflict(f"Cannot transition ticket from {ticket.status} to {new_status}")
        if new_status == MaintenanceTicket.Status.RESOLVED:
            status = connection_status(ticket.machine_id)
            ticket.reassessment_before_pof = ticket.pof
            if status in {"UNAVAILABLE", "STALE"}:
                if not operator_note.strip():
                    raise ValidationFailed("operator_note is required when reassessment is not possible")
                ticket.reassessment_possible = False
                ticket.reassessment_note = operator_note.strip()
            else:
                assessment = score_machine(ticket.machine_id)
                ticket.reassessment_possible = True
                ticket.reassessment_after_pof = assessment["pof_72h"]
                ticket.reassessment_note = operator_note.strip()
        ticket.status = new_status
        if reason.strip():
            ticket.notes = f"{ticket.notes}\n{reason.strip()}".strip()
        ticket.save()
        _write_log(ticket.machine_id, "TICKET_TRANSITION", actor, reason, ticket)
        return ticket


def ticket_payload(ticket: MaintenanceTicket) -> dict[str, Any]:
    """Serialize a ticket for API and UI consumers."""
    return _payload(ticket)
