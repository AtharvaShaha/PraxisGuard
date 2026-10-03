"""Approval envelopes and the single state-changing action executor."""

import hashlib
import json
import os
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from core_db.models import (
    AgentRun,
    MaintenanceTicket,
    ProposedAction,
    ProposedActionStatus,
    ProposedActionType,
)

from .errors import Conflict, ValidationFailed

DEFAULT_TTL_SECONDS = 900


@dataclass(frozen=True)
class ApprovalContext:
    proposal_id: int


_active_context: ContextVar[ApprovalContext | None] = ContextVar("praxis_approval_context", default=None)


def require_active_context(context: ApprovalContext) -> None:
    if _active_context.get() != context:
        raise PermissionError("Mutating services require an ApprovalContext from execute_action()")


def _normalized(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _normalized(value[k]) for k in sorted(value)}
    if isinstance(value, list):
        return [_normalized(item) for item in value]
    return value


def _key(machine_id: str, action_type: str, params: dict[str, Any], ticket_id: str) -> str:
    payload = json.dumps(
        {"machine_id": machine_id.strip(), "action_type": action_type, "params": _normalized(params),
         "ticket_id": ticket_id.strip()},
        sort_keys=True, separators=(",", ":"), default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _ttl() -> int:
    return int(os.getenv("PRAXIS_APPROVAL_TTL_SECONDS", str(DEFAULT_TTL_SECONDS)))


def propose_action(
    action_type: str,
    params: dict[str, Any],
    *,
    machine_id: str = "",
    run: AgentRun | None = None,
    ticket: MaintenanceTicket | None = None,
    is_simulated: bool = True,
) -> ProposedAction:
    action_type = action_type.strip().upper()
    if action_type not in ProposedActionType.values:
        raise ValidationFailed(f"unsupported action_type '{action_type}'")
    machine_id = machine_id.strip()
    ticket_id = ticket.ticket_id if ticket else str(params.get("ticket_id", ""))
    key = _key(machine_id, action_type, params, ticket_id)
    existing = ProposedAction.objects.filter(idempotency_key=key).first()
    if existing:
        return existing
    try:
        with transaction.atomic():
            return ProposedAction.objects.create(
                machine_id=machine_id, action_type=action_type, params=_normalized(params),
                idempotency_key=key, is_simulated=is_simulated, run=run, ticket=ticket,
                expires_at=timezone.now() + timedelta(seconds=_ttl()),
            )
    except IntegrityError:
        return ProposedAction.objects.get(idempotency_key=key)


def _expire_if_needed(action: ProposedAction) -> ProposedAction:
    if action.status in {ProposedActionStatus.PENDING, ProposedActionStatus.APPROVED} and action.expires_at <= timezone.now():
        action.status = ProposedActionStatus.EXPIRED
        action.error = "Approval expired"
        action.save(update_fields=["status", "error"])
    return action


def reject_action(action_id: int, acting_user: Any, reason: str = "") -> ProposedAction:
    expired = False
    with transaction.atomic():
        action = ProposedAction.objects.select_for_update().get(pk=action_id)
        _expire_if_needed(action)
        expired = action.status == ProposedActionStatus.EXPIRED
        if not expired and action.status != ProposedActionStatus.PENDING:
            raise Conflict(f"Action is {action.status.lower()}, not pending")
        if not expired:
            action.status = ProposedActionStatus.REJECTED
            action.decided_by = acting_user
            action.decided_at = timezone.now()
            action.reject_reason = reason.strip()
            action.save(update_fields=["status", "decided_by", "decided_at", "reject_reason"])
    if expired:
        raise Conflict("Action has expired")
    return action


def approve_action(action_id: int, acting_user: Any) -> ProposedAction:
    expired = False
    with transaction.atomic():
        action = ProposedAction.objects.select_for_update().select_related("run").get(pk=action_id)
        _expire_if_needed(action)
        expired = action.status == ProposedActionStatus.EXPIRED
        if expired:
            pass
        elif action.status != ProposedActionStatus.PENDING:
            raise Conflict(f"Action is {action.status.lower()}, not pending")
        if expired:
            pass
        elif action.run and not getattr(settings, "PRAXIS_ALLOW_SELF_APPROVE", False):
            requested_by = (action.run.requested_by or "").strip().lower()
            identity = str(getattr(acting_user, "username", "") or getattr(acting_user, "email", "")).strip().lower()
            if requested_by and identity and requested_by == identity:
                raise Conflict("The proposer cannot approve their own action")
        if not expired:
            action.status = ProposedActionStatus.APPROVED
            action.decided_by = acting_user
            action.decided_at = timezone.now()
            action.save(update_fields=["status", "decided_by", "decided_at"])
            _execute_locked(action)
            action.refresh_from_db()
    if expired:
        raise Conflict("Action has expired")
    return action


def execute_action(action_id: int) -> ProposedAction:
    expired = False
    with transaction.atomic():
        action = ProposedAction.objects.select_for_update().get(pk=action_id)
        _expire_if_needed(action)
        expired = action.status == ProposedActionStatus.EXPIRED
        if expired:
            pass
        elif action.status != ProposedActionStatus.APPROVED:
            raise Conflict(f"Action is {action.status.lower()}, not approved")
        if not expired:
            _execute_locked(action)
            action.refresh_from_db()
    if expired:
        raise Conflict("Action has expired")
    return action


def _execute_locked(action: ProposedAction) -> None:
    context = ApprovalContext(proposal_id=action.pk)
    params = dict(action.params)
    token = _active_context.set(context)
    try:
        if action.action_type == ProposedActionType.ORDER_PART:
            from .maintenance import order_replacement_part
            result = order_replacement_part(approval_context=context, **params)
        elif action.action_type == ProposedActionType.BOOK_TECHNICIAN:
            from .maintenance import schedule_certified_technician
            result = schedule_certified_technician(approval_context=context, **params)
        elif action.action_type == ProposedActionType.NEGOTIATE_PATIENT_SLOT:
            from .maintenance import negotiate_patient_slot
            result = negotiate_patient_slot(approval_context=context, **params)
        elif action.action_type == ProposedActionType.RESERVE_BACKUP:
            from .network import reserve_backup
            result = reserve_backup(approval_context=context, **params)
        elif action.action_type == ProposedActionType.DISPATCH_COURIER:
            from .network import dispatch_courier
            result = dispatch_courier(approval_context=context, **params)
        elif action.action_type == ProposedActionType.SCHEDULE_STERILIZATION:
            from .network import schedule_sterilization
            result = schedule_sterilization(approval_context=context, **params)
        elif action.action_type == ProposedActionType.SEND_ALERT:
            result = {"ok": True, **params, "simulated": True, "provider": "simulated-alert"}
        else:
            raise ValidationFailed(f"unsupported action_type '{action.action_type}'")
    except Exception as exc:
        action.status = ProposedActionStatus.FAILED
        action.error = str(exc)
        action.save(update_fields=["status", "error"])
        _active_context.reset(token)
        return
    _active_context.reset(token)
    if not result.get("ok", False):
        action.status = ProposedActionStatus.FAILED
        action.result = json.loads(json.dumps({**result, "simulated": action.is_simulated}, default=str))
        action.error = str(result.get("error", "Action failed"))
    else:
        action.status = ProposedActionStatus.EXECUTED
        action.result = json.loads(json.dumps({**result, "simulated": action.is_simulated}, default=str))
    action.save(update_fields=["status", "result", "error"])
