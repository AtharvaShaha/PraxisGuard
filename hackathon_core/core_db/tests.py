import json
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase

from core_db.models import AgentLog, AgentRun, HospitalNetworkNode, NetworkEquipment, SensorReading
from core_db.services.errors import Conflict, NotFound, ValidationFailed
from core_db.services.registry import list_machines
from core_db.services.telemetry import connection_status, ingest_reading
from core_db.services.runs import create_run


class RegistryCommandTests(TestCase):
    def setUp(self) -> None:
        self.home = HospitalNetworkNode.objects.create(
            hospital_id="TEST-HOME", name="Test Home", latitude=19.0, longitude=73.0, is_home=True
        )

    def test_backfill_is_idempotent_and_tags_rows(self) -> None:
        SensorReading.objects.create(
            machine_id="TELEM-01", vibration_mm_s=1, temperature_c=2, pressure_kpa=3
        )
        with self.settings(PRAXIS_HOME_HOSPITAL_ID="TEST-HOME"):
            call_command("backfill_machines")
            call_command("backfill_machines")
        row = NetworkEquipment.objects.get(machine_id="TELEM-01")
        self.assertEqual(NetworkEquipment.objects.filter(machine_id="TELEM-01").count(), 1)
        self.assertEqual(row.node_id, self.home.id)
        self.assertEqual(row.registered_source, NetworkEquipment.RegisteredSource.BACKFILL)

    def test_verify_reports_orphans_and_counts(self) -> None:
        SensorReading.objects.create(
            machine_id="ORPHAN-01", vibration_mm_s=1, temperature_c=2, pressure_kpa=3
        )
        output = StringIO()
        call_command("verify_machine_refs", stdout=output)
        self.assertIn("ORPHAN-01: 1", output.getvalue())


class RegistryMigrationTests(TestCase):
    def test_seed_twice_has_stable_registry_count(self) -> None:
        call_command("seed_praxis_data")
        first = NetworkEquipment.objects.count()
        call_command("seed_praxis_data")
        self.assertEqual(NetworkEquipment.objects.count(), first)
        self.assertEqual(
            NetworkEquipment.objects.filter(node__is_home=True, registered_source="seed").count(), 8
        )

    def test_home_fleet_is_not_a_backup_candidate(self) -> None:
        home_machine = NetworkEquipment.objects.create(
            node=self.home_node(), machine_id="HOME-01", machine_type="ventilator"
        )
        from agents import mock_services

        with self.settings(PRAXIS_HOME_HOSPITAL_ID="HOME-TEST"):
            self.assertEqual(mock_services.search_network("ventilator", 100), [])
        self.assertEqual(home_machine.node.is_home, True)

    def test_reservation_rejects_home_machine(self) -> None:
        home = self.home_node()
        NetworkEquipment.objects.create(
            node=home, machine_id="HOME-02", machine_type="ventilator"
        )
        from agents.tools import reserve_backup_equipment

        response = json.loads(
            reserve_backup_equipment.run(
                hospital_id="HOME-TEST", machine_id="HOME-02", for_machine_id="FAIL-01"
            )
        )
        self.assertFalse(response["ok"])
        self.assertIn("home fleet", response["error"])

    def home_node(self) -> HospitalNetworkNode:
        return HospitalNetworkNode.objects.create(
            hospital_id="HOME-TEST", name="Home", latitude=19.0, longitude=73.0, is_home=True
        )


class RegistrySchemaMigrationTests(TransactionTestCase):
    reset_sequences = True

    def _migrate(self, name: str) -> None:
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate([("core_db", name)])

    def tearDown(self) -> None:
        self._migrate("0005_networkequipment_registry_fields")
        super().tearDown()

    def test_previous_populated_schema_preserves_equipment(self) -> None:
        self._migrate("0003_praxisguard_domain")
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        old_apps = executor.loader.project_state(
            [("core_db", "0003_praxisguard_domain")]
        ).apps
        node = old_apps.get_model("core_db", "HospitalNetworkNode").objects.create(
            hospital_id="MIGRATE-HOME", name="Migration Home", latitude=1, longitude=1
        )
        old_apps.get_model("core_db", "NetworkEquipment").objects.create(
            node=node, machine_id="MIGRATE-01", machine_type="ventilator"
        )
        self._migrate("0005_networkequipment_registry_fields")
        self.assertTrue(NetworkEquipment.objects.filter(machine_id="MIGRATE-01").exists())

    def test_fresh_registry_migration_creates_new_fields(self) -> None:
        self._migrate("0003_praxisguard_domain")
        self._migrate("0005_networkequipment_registry_fields")
        self.assertEqual(NetworkEquipment.objects.count(), 0)
        self.assertTrue(hasattr(NetworkEquipment, "registered_source"))


class ServiceLayerTests(TestCase):
    def setUp(self) -> None:
        node = HospitalNetworkNode.objects.create(
            hospital_id="SERVICE-HOME", name="Service Home", latitude=19.0, longitude=73.0, is_home=True
        )
        NetworkEquipment.objects.create(
            node=node, machine_id="SERVICE-01", machine_type="ventilator",
            category="ventilator", is_active=True,
        )

    def test_ingest_validates_registry_and_source(self) -> None:
        reading = ingest_reading("SERVICE-01", 1, 40, 3, source="simulated")
        self.assertEqual(reading.source, "simulated")
        self.assertEqual(connection_status("SERVICE-01"), "SIMULATED")
        with self.assertRaises(ValidationFailed):
            ingest_reading("SERVICE-01", "bad", 40, 3)
        with self.assertRaises(NotFound):
            ingest_reading("UNKNOWN", 1, 40, 3)

    def test_inactive_machine_is_rejected_and_registry_is_paginated(self) -> None:
        NetworkEquipment.objects.filter(machine_id="SERVICE-01").update(is_active=False)
        with self.assertRaises(Conflict):
            ingest_reading("SERVICE-01", 1, 40, 3)
        self.assertEqual(list_machines(page=1, page_size=1)["total"], 1)


class AgentRunTrackingTests(TestCase):
    def setUp(self) -> None:
        node = HospitalNetworkNode.objects.create(
            hospital_id="RUN-HOME", name="Run Home", latitude=19.0, longitude=73.0, is_home=True
        )
        self.machine = NetworkEquipment.objects.create(
            node=node, machine_id="RUN-01", machine_type="ventilator", is_active=True
        )

    def test_agent_log_is_append_only(self) -> None:
        row = AgentLog.objects.create(
            machine_id=self.machine.machine_id, status="STARTED", risk_score=0,
            recommendation="started"
        )
        row.status = "CHANGED"
        with self.assertRaises(RuntimeError):
            row.save()
        with self.assertRaises(RuntimeError):
            row.delete()
        self.assertEqual(AgentLog.objects.get(pk=row.pk).status, "STARTED")

    def test_second_active_run_returns_conflict_with_existing_id(self) -> None:
        first = create_run(self.machine.machine_id, "deterministic")
        with self.assertRaises(Conflict) as caught:
            create_run(self.machine.machine_id, "deterministic")
        self.assertEqual(caught.exception.active_run_id, str(first.run_id))

# Create your tests here.
