"""Remove only old simulator-owned telemetry."""

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core_db.models import SensorReading


class Command(BaseCommand):
    help = "Delete simulated readings older than the supplied number of days."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("days", type=int, help="Age threshold in days")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["days"] < 0:
            raise CommandError("days must be non-negative")
        cutoff = timezone.now() - timedelta(days=options["days"])
        deleted, _ = SensorReading.objects.filter(
            source=SensorReading.Source.SIMULATED, timestamp__lt=cutoff
        ).delete()
        self.stdout.write(self.style.SUCCESS(f"Deleted {deleted} simulated readings older than {options['days']} days."))
