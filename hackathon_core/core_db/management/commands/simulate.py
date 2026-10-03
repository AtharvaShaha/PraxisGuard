"""Run the registry-backed multi-machine telemetry simulator."""

from __future__ import annotations

import time
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from core_db.services.simulator import (
    SCENARIOS,
    active_home_machines,
    build_profiles,
    emit_reading,
    load_scenarios,
)


class Command(BaseCommand):
    help = "Generate deterministic simulated telemetry for active home-fleet machines."

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument("--machines", default="all", help="all or comma-separated machine IDs")
        parser.add_argument("--interval", type=float, default=5.0, help="Seconds between samples")
        parser.add_argument("--duration", type=float, default=0.0, help="Seconds to run; zero runs until stopped")
        parser.add_argument("--seed", type=int, default=42, help="Seed for reproducible signals")
        parser.add_argument("--scenario-config", default="", help="JSON file mapping machine IDs to scenarios")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["interval"] <= 0 or options["duration"] < 0:
            raise CommandError("interval must be positive and duration cannot be negative")
        requested = None if options["machines"] == "all" else [
            machine_id.strip() for machine_id in options["machines"].split(",") if machine_id.strip()
        ]
        try:
            configured = load_scenarios(options["scenario_config"])
        except (OSError, ValueError) as exc:
            raise CommandError(str(exc)) from exc
        machines = active_home_machines(requested)
        if requested and len(machines) != len(set(requested)):
            found = {machine.machine_id for machine in machines}
            missing = sorted(set(requested) - found)
            self.stdout.write(f"Rejected {len(missing)} machine IDs: {', '.join(missing)}")
            raise CommandError(f"Machines are not active home-fleet registrations: {', '.join(missing)}")
        if not machines:
            raise CommandError("No active home-fleet machines found")
        registered_ids = {machine.machine_id for machine in machines}
        unregistered_config = sorted(set(configured) - registered_ids)
        if unregistered_config:
            self.stdout.write(
                f"Rejected {len(unregistered_config)} configured machine IDs: "
                + ", ".join(unregistered_config)
            )
            raise CommandError("Scenario config contains machines outside the active home fleet")
        profiles = build_profiles(machines, options["seed"], configured)
        invalid = [profile.scenario for profile in profiles if profile.scenario not in SCENARIOS]
        if invalid:
            raise CommandError(f"Unsupported scenarios: {', '.join(invalid)}")
        started = time.monotonic()
        sample_number = 0
        counts = {profile.machine.machine_id: 0 for profile in profiles}
        self.stdout.write("SIMULATED telemetry; database is the sole output owner.")
        self.stdout.write("Assignments: " + ", ".join(
            f"{profile.machine.machine_id}={profile.scenario}" for profile in profiles
        ))
        try:
            while True:
                for profile in profiles:
                    reading = emit_reading(profile, sample_number)
                    if reading is not None:
                        counts[profile.machine.machine_id] += 1
                sample_number += 1
                if options["duration"] and time.monotonic() - started >= options["duration"]:
                    break
                time.sleep(options["interval"])
        except KeyboardInterrupt:
            self.stdout.write("Simulation stopped by user.")
        self.stdout.write("Rows: " + ", ".join(f"{machine_id}={count}" for machine_id, count in counts.items()))
