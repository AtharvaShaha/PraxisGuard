"""Check PraxisGuard configuration and database readiness without exposing secrets."""

import os
from typing import Iterable

from django.conf import settings
from django.core.management import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

ENV_NAMES = (
    "DATABASE_URL", "DJANGO_SECRET_KEY", "DJANGO_DEBUG", "ALLOWED_HOSTS",
    "PRAXIS_CORS_ORIGINS", "GEMINI_API_KEY", "N8N_WEBHOOK_URL",
    "PRAXIS_HOME_HOSPITAL_ID", "PRAXIS_DEFAULT_MACHINE_MODEL", "PRAXIS_THRESHOLDS",
    "PRAXIS_SIMULATOR_SCENARIOS", "STALE_AFTER_SECONDS", "PRAXIS_DEMO_MODE",
    "PRAXIS_ALLOW_SELF_APPROVE", "PRAXIS_AUTH_SECRET", "PRAXIS_AUTH_TOKEN_TTL_SECONDS",
    "PRAXIS_INGEST_KEY", "PRAXIS_RUN_TIMEOUT_S",
)


class Command(BaseCommand):
    help = "Check database connectivity, migrations, tables, and environment configuration."

    def _row(self, status: str, check: str, detail: str) -> None:
        if status == "FAIL":
            self.failed = True
        self.stdout.write(f"{status:<5} | {check:<24} | {detail}")

    def handle(self, *args: object, **options: object) -> None:
        self.failed = False
        self.stdout.write("STATUS | CHECK                    | DETAIL")
        self.stdout.write("-------+--------------------------+------------------------------")
        self._row("PASS", "DEBUG", str(settings.DEBUG).lower())

        required_secret = bool(os.getenv("DJANGO_SECRET_KEY")) or settings.DEBUG
        self._row("PASS" if required_secret else "FAIL", "DJANGO_SECRET_KEY", "present" if os.getenv("DJANGO_SECRET_KEY") else "missing")

        present = sum(bool(os.getenv(name, "").strip()) for name in ENV_NAMES)
        self._row("PASS" if present else "WARN", "environment variables", f"{present}/{len(ENV_NAMES)} present (names only)")

        database_url = os.getenv("DATABASE_URL", "").strip()
        ssl_required = settings.DATABASES["default"].get("OPTIONS", {}).get("sslmode") == "require"
        if database_url:
            self._row("PASS" if ssl_required else "WARN", "database SSL", "sslmode=require" if ssl_required else "not required/configured")
        else:
            self._row("WARN", "database SSL", "SQLite fallback; no network SSL")

        try:
            connection.ensure_connection()
            self._row("PASS", "DB connectivity", "connected")
        except Exception as exc:
            self._row("FAIL", "DB connectivity", f"{type(exc).__name__}: {exc}")

        try:
            executor = MigrationExecutor(connection)
            plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
            self._row("PASS" if not plan else "WARN", "pending migrations", str(len(plan)))
        except Exception as exc:
            self._row("FAIL", "pending migrations", f"{type(exc).__name__}: {exc}")

        try:
            from core_db.models import (AgentLog, HospitalNetworkNode, MaintenanceTicket,
                                        NetworkEquipment, PartOrder, SensorReading,
                                        SparePartInventory, TechnicianSchedule)
            models: Iterable[type] = (
                AgentLog, HospitalNetworkNode, MaintenanceTicket, NetworkEquipment,
                PartOrder, SensorReading, SparePartInventory, TechnicianSchedule,
            )
            existing = set(connection.introspection.table_names())
            missing = [model._meta.db_table for model in models if model._meta.db_table not in existing]
            self._row("PASS" if not missing else "FAIL", "required tables", "all present" if not missing else ", ".join(missing))
        except Exception as exc:
            self._row("FAIL", "required tables", f"{type(exc).__name__}: {exc}")
        if self.failed:
            raise CommandError("PraxisGuard doctor found one or more failures")
