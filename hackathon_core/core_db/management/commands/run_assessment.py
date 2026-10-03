"""Run and print one tracked assessment."""

import json

from django.core.management.base import BaseCommand, CommandError

from core_db.services.errors import Conflict, NotFound
from core_db.services.runs import create_run
from agents.crew import execute_agent_run
from core_db.models import AgentRun


class Command(BaseCommand):
    help = "Run a tracked assessment for a registered machine."

    def add_arguments(self, parser) -> None:
        parser.add_argument("machine_id")
        parser.add_argument("--mode", choices=["llm", "deterministic"], default="deterministic")

    def handle(self, *args, **options) -> None:
        try:
            run = create_run(options["machine_id"], options["mode"], requested_by="manage.py")
        except (Conflict, NotFound) as exc:
            raise CommandError(str(exc)) from exc
        execute_agent_run(str(run.run_id))
        run = AgentRun.objects.get(run_id=run.run_id)
        self.stdout.write(json.dumps({
            "run": {
                "run_id": str(run.run_id), "machine_id": run.machine_id,
                "status": run.status, "mode": run.mode, "error_code": run.error_code,
                "error_message": run.error_message, "result": run.result,
            },
            "steps": [
                {"sequence": step.sequence, "agent_name": step.agent_name, "task": step.task,
                 "tool_name": step.tool_name, "status": step.status, "error": step.error}
                for step in run.steps.all()
            ],
            "logs": [
                {"id": row.pk, "agent_name": row.agent_name, "action_type": row.action_type,
                 "status": row.status, "recommendation": row.recommendation}
                for row in run.logs.all()
            ],
        }, default=str))
