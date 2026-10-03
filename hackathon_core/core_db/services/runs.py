"""Tracked, single-machine assessment runs."""

import os
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from core_db.models import AgentRun, AgentRunMode, AgentRunStatus, AgentRunStep, NetworkEquipment
from .errors import Conflict, NotFound


class RunTimedOut(Exception):
    """Raised internally when a run exceeds its configured budget."""


@dataclass
class RunContext:
    run_id: str
    mode: str
    started_at: Any
    sequence: int = 0

    def check_timeout(self) -> None:
        timeout = int(os.getenv("PRAXIS_RUN_TIMEOUT_S", "120"))
        if timezone.now() - self.started_at > timedelta(seconds=timeout):
            raise RunTimedOut

    def step(self, agent_name: str, task: str, tool_name: str = "", input_summary: str = "") -> "TrackedStep":
        self.check_timeout()
        self.sequence += 1
        row = AgentRunStep.objects.create(
            run_id=self.run_id, sequence=self.sequence, agent_name=agent_name,
            task=task, tool_name=tool_name, status="RUNNING",
            input_summary=input_summary[:2000],
        )
        return TrackedStep(self, row)


class TrackedStep:
    def __init__(self, context: RunContext, row: AgentRunStep):
        self.context, self.row = context, row

    def complete(self, output: Any) -> None:
        self.row.status = "COMPLETED"
        self.row.finished_at = timezone.now()
        self.row.output_summary = str(output)[:4000]
        self.row.save(update_fields=["status", "finished_at", "output_summary"])

    def fail(self, error: Exception | str) -> None:
        self.row.status = "FAILED"
        self.row.finished_at = timezone.now()
        self.row.error = str(error)[:4000]
        self.row.save(update_fields=["status", "finished_at", "error"])


def create_run(machine_id: str, mode: str, requested_by: str = "") -> AgentRun:
    mode = mode.strip().upper()
    if mode not in AgentRunMode.values:
        raise ValueError("mode must be llm or deterministic")
    try:
        with transaction.atomic():
            machine = NetworkEquipment.objects.select_for_update().filter(
                machine_id=machine_id.strip(), is_active=True
            ).first()
            if machine is None:
                raise NotFound(f"Unknown machine '{machine_id}'")
            active = AgentRun.objects.filter(
                machine=machine, status__in=[AgentRunStatus.QUEUED, AgentRunStatus.RUNNING]
            ).first()
            if active:
                raise Conflict(
                    f"Machine '{machine_id}' already has an active run",
                    active_run_id=str(active.run_id),
                )
            return AgentRun.objects.create(
                machine=machine, mode=mode, requested_by=requested_by.strip()
            )
    except IntegrityError as exc:
        active = AgentRun.objects.filter(
            machine__machine_id=machine_id.strip(),
            status__in=[AgentRunStatus.QUEUED, AgentRunStatus.RUNNING],
        ).first()
        if active:
            raise Conflict("Machine already has an active run", active_run_id=str(active.run_id)) from exc
        raise


def start_context(run: AgentRun) -> RunContext:
    now = timezone.now()
    AgentRun.objects.filter(run_id=run.run_id).update(
        status=AgentRunStatus.RUNNING, started_at=now
    )
    return RunContext(str(run.run_id), run.mode, now)


def finish_run(run_id: str, result: dict[str, Any]) -> None:
    AgentRun.objects.filter(run_id=run_id).update(
        status=AgentRunStatus.COMPLETED, finished_at=timezone.now(), result=result
    )


def fail_run(run_id: str, code: str, message: str, result: dict[str, Any] | None = None) -> None:
    AgentRun.objects.filter(run_id=run_id).update(
        status=AgentRunStatus.TIMED_OUT if code == "RUN_TIMEOUT" else AgentRunStatus.FAILED,
        finished_at=timezone.now(), error_code=code, error_message=message,
        result=result or {},
    )
