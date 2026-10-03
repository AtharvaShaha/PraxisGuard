"""Register telemetry machine IDs that are not yet in the machine registry."""

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from core_db.models import HospitalNetworkNode, NetworkEquipment, SensorReading


class Command(BaseCommand):
    help = "Backfill distinct SensorReading machine IDs into the home registry node."

    @transaction.atomic
    def handle(self, *args: Any, **options: Any) -> None:
        home_id = getattr(settings, "PRAXIS_HOME_HOSPITAL_ID", "").strip()
        home = HospitalNetworkNode.objects.filter(hospital_id=home_id).first()
        if home is None:
            self.stdout.write(self.style.ERROR(
                f"Home hospital '{home_id}' does not resolve; no machines were backfilled."
            ))
            return

        machine_ids = SensorReading.objects.order_by().values_list("machine_id", flat=True).distinct()
        created: list[str] = []
        skipped: list[str] = []
        for machine_id in machine_ids:
            machine_id = machine_id.strip()
            if not machine_id or NetworkEquipment.objects.filter(machine_id=machine_id).exists():
                skipped.append(machine_id or "<blank>")
                continue
            NetworkEquipment.objects.create(
                node=home,
                machine_id=machine_id,
                machine_type="",
                model_name="",
                category="",
                ward_id="",
                registered_source=NetworkEquipment.RegisteredSource.BACKFILL,
            )
            created.append(machine_id)

        self.stdout.write(f"Created ({len(created)}): {', '.join(created) or 'none'}")
        self.stdout.write(f"Skipped ({len(skipped)}): {', '.join(skipped) or 'none'}")
