"""Synchronous PraxisGuard orchestration with an optional CrewAI facade."""
import json
import logging
import os
from typing import Any, Dict

from .tools import (
    CONTINGENCY_TOOLS,
    LOGISTICS_TOOLS,
    SENSOR_TOOLS,
    calculate_failure_probability,
    check_parts_inventory,
    commit_agent_decision,
    negotiate_patient_slot,
    order_replacement_part,
    query_affiliated_hospitals_api,
    reserve_backup_equipment,
    schedule_certified_technician,
    send_charge_nurse_alert,
    set_run_context,
    reset_run_context,
    record_agent_callback,
)
from core_db.models import AgentRun, AgentRunMode
from core_db.services.runs import RunTimedOut, fail_run, finish_run, start_context

logger = logging.getLogger("praxisguard.crew")

try:
    from crewai import Agent, Crew, Task
except Exception:  # pragma: no cover - optional dependency
    Agent = Crew = Task = None


def _parse(value: Any) -> Dict[str, Any]:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"ok": False, "error": value}
    return value if isinstance(value, dict) else {"value": value}


def _agent_step_callback(step_output: Any) -> None:
    record_agent_callback("CREWAI", "Agent step callback", step_output, "AGENT_STEP_CALLBACK")


def _task_callback(task_output: Any) -> None:
    record_agent_callback("CREWAI", "Task callback", task_output, "TASK_CALLBACK")


def _build_crewai_facade():
    if not all((Agent, Crew, Task)):
        return None
    model = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    try:
        sensor = Agent(role="SensorAgent", goal="Assess deterministic telemetry risk", backstory="Telemetry analyst", tools=SENSOR_TOOLS, llm=model, step_callback=_agent_step_callback, verbose=False)
        logistics = Agent(role="LogisticsAgent", goal="Coordinate maintenance resources", backstory="Supply chain coordinator", tools=LOGISTICS_TOOLS, llm=model, step_callback=_agent_step_callback, verbose=False)
        contingency = Agent(role="ContingencyAgent", goal="Coordinate safe backup routing", backstory="Mutual aid dispatcher", tools=CONTINGENCY_TOOLS, llm=model, step_callback=_agent_step_callback, verbose=False)
        tasks = [
            Task(description="Assess telemetry and PoF", expected_output="Structured sensor assessment", agent=sensor, callback=_task_callback),
            Task(description="Plan parts and technician resources", expected_output="Structured logistics response", agent=logistics, callback=_task_callback),
            Task(description="Plan backup and patient contingency", expected_output="Structured contingency response", agent=contingency, callback=_task_callback),
        ]
        return Crew(agents=[sensor, logistics, contingency], tasks=tasks, process="sequential", verbose=False)
    except Exception:
        logger.exception("CrewAI facade unavailable; using deterministic orchestration")
        return None


crewai_facade = _build_crewai_facade()


def _run(tool: Any, *args: Any, **kwargs: Any) -> Any:
    runner = getattr(tool, "run", tool)
    return runner(*args, **kwargs)


def run_crew_sync(
    machine_id: str = "VENT-ICU-01", run_id: str | None = None,
    mode: str = AgentRunMode.DETERMINISTIC,
) -> Dict[str, Any]:
    """Run the ORM-backed workflow synchronously; safe for FastAPI BackgroundTasks."""
    context = None
    token = None
    if run_id:
        run = AgentRun.objects.get(run_id=run_id)
        context = start_context(run)
        token = set_run_context(context)
    try:
        sensor_start = context.step("SENSOR", "Assess telemetry") if context else None
        if context:
            from .tools import _log
            _log("SENSOR", "AGENT_STARTED", machine_id, "STARTED", 0.0, "Sensor agent started")
        sensor = _parse(_run(calculate_failure_probability, machine_id=machine_id))
        if sensor_start:
            sensor_start.complete(sensor)
        if not sensor.get("ok"):
            return {"ok": False, "machine_id": machine_id, "sensor": sensor}
        pof = float(sensor.get("pof_72h", 0.0))
        model = sensor.get("machine_model", "VentPro-V500")
        severity = sensor.get("severity", "NORMAL")
        _run(commit_agent_decision, "SENSOR", machine_id, severity, pof, "Telemetry assessment completed", json.dumps(sensor))
        if context:
            _log("SENSOR", "TASK_COMPLETED", machine_id, "COMPLETED", pof, "Telemetry task completed")

        logistics_task = context.step("LOGISTICS", "Plan parts and technician resources") if context else None
        if context:
            _log("LOGISTICS", "AGENT_STARTED", machine_id, "STARTED", pof, "Logistics agent started")
        logistics: Dict[str, Any] = {"parts": [], "technician": None}
        for sku in ("VP5-BLW-02", "VP5-FLW-04"):
            inventory = _parse(_run(check_parts_inventory, model, sku))
            logistics["parts"].append(inventory)
            if inventory.get("ok") and not inventory.get("in_stock"):
                logistics["parts"].append(_parse(_run(order_replacement_part, sku, inventory.get("preferred_supplier_id") or "SUP-MEDPARTS", machine_id)))
        logistics["technician"] = _parse(_run(schedule_certified_technician, machine_id, "CRITICAL" if pof >= 0.85 else "URGENT"))
        _run(commit_agent_decision, "LOGISTICS", machine_id, "LOGISTICS_REVIEWED", pof, "Parts and technician resources evaluated", json.dumps(logistics, default=str))
        if logistics_task:
            logistics_task.complete(logistics)
        if context:
            _log("LOGISTICS", "TASK_COMPLETED", machine_id, "COMPLETED", pof, "Logistics task completed")

        contingency_task = context.step("CONTINGENCY", "Plan backup and patient contingency") if context else None
        if context:
            _log("CONTINGENCY", "AGENT_STARTED", machine_id, "STARTED", pof, "Contingency agent started")
        contingency: Dict[str, Any] = {"network": _parse(_run(query_affiliated_hospitals_api, "ventilator"))}
        result = contingency["network"].get("results", [])
        if result and pof >= 0.85:
            candidate = result[0]
            backup_id = candidate.get("available_machines", [None])[0]
            if backup_id:
                contingency["reservation"] = _parse(_run(reserve_backup_equipment, candidate["hospital_id"], backup_id, machine_id))
        if pof >= 0.70:
            contingency["alert"] = _parse(_run(send_charge_nurse_alert, machine_id, severity, f"PraxisGuard assessment: PoF {pof:.2f}; review maintenance plan."))
        _run(commit_agent_decision, "CONTINGENCY", machine_id, "CONTINGENCY_REVIEWED", pof, "Backup network and alert path evaluated", json.dumps(contingency, default=str))
        if contingency_task:
            contingency_task.complete(contingency)
        if context:
            _log("CONTINGENCY", "TASK_COMPLETED", machine_id, "COMPLETED", pof, "Contingency task completed")
        return {"ok": True, "machine_id": machine_id, "pof_72h": pof, "method": "heuristic", "severity": severity, "sensor": sensor, "logistics": logistics, "contingency": contingency}
    except RunTimedOut:
        raise
    finally:
        if token:
            reset_run_context(token)


def execute_agent_run(run_id: str) -> None:
    run = AgentRun.objects.get(run_id=run_id)
    try:
        if run.mode == AgentRunMode.LLM and not os.getenv("GEMINI_API_KEY", "").strip():
            fail_run(run_id, "LLM_NOT_CONFIGURED", "GEMINI_API_KEY is not configured")
            return
        result = run_crew_sync(str(run.machine_id), run_id=run_id, mode=run.mode)
        if result.get("ok"):
            finish_run(run_id, result)
        else:
            fail_run(run_id, "ASSESSMENT_FAILED", str(result))
    except RunTimedOut:
        fail_run(run_id, "RUN_TIMEOUT", "Assessment exceeded PRAXIS_RUN_TIMEOUT_S")
    except Exception as exc:
        logger.exception("assessment run %s failed", run_id)
        fail_run(run_id, "RUN_FAILED", f"{type(exc).__name__}: {exc}")


__all__ = ["run_crew_sync", "execute_agent_run", "crewai_facade"]