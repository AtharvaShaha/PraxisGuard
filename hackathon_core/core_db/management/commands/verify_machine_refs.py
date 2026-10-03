"""Report telemetry machine IDs that are missing from the canonical registry."""

from typing import Any

from django.core.management.base import BaseCommand
from django.db.models import Count

from core_db.models import NetworkEquipment, SensorReading


class Command(BaseCommand):
    help = "Report orphan telemetry readings and reading counts per machine."

    def handle(self, *args: Any, **options: Any) -> None:
        registry_ids = NetworkEquipment.objects.values("machine_id")
        orphan_counts = (
            SensorReading.objects.exclude(machine_id__in=registry_ids)
            .values("machine_id")
            .annotate(count=Count("id"))
            .order_by("machine_id")
        )
        self.stdout.write("Orphan readings:")
        if not orphan_counts:
            self.stdout.write("none")
        else:
            for row in orphan_counts:
                self.stdout.write(f"{row['machine_id']}: {row['count']}")

        self.stdout.write("Counts per machine:")
        counts = (
            SensorReading.objects.values("machine_id")
            .annotate(count=Count("id"))
            .order_by("machine_id")
        )
        if not counts:
            self.stdout.write("none")
        else:
            for row in counts:
                self.stdout.write(f"{row['machine_id']}: {row['count']}")
