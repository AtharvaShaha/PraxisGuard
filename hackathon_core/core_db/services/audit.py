"""Audit-log queries."""

from typing import Optional

from core_db.models import AgentLog


def list_agent_logs(limit: int = 50, machine_id: Optional[str] = None) -> list[AgentLog]:
    query = AgentLog.objects.all()
    if machine_id:
        query = query.filter(machine_id=machine_id.strip())
    return list(query.order_by("-timestamp")[:limit])
