import json
import ast
from datetime import timedelta
from io import StringIO
from concurrent.futures import ThreadPoolExecutor
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, close_old_connections
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from core_db.models import (
    AgentLog, AgentRun, HospitalNetworkNode, NetworkEquipment, SensorReading,
    ProposedAction, ProposedActionStatus, TechnicianSchedule, MaintenanceTicket,
)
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
        self.assertTrue(response["ok"])
        self.assertEqual(response["status"], ProposedActionStatus.PENDING)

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


class TicketLifecycleTests(TestCase):
    def setUp(self) -> None:
        node = HospitalNetworkNode.objects.create(
            hospital_id="TICKET-HOME", name="Ticket Home", latitude=19.0, longitude=73.0, is_home=True
        )
        self.machine = NetworkEquipment.objects.create(
            node=node, machine_id="TICKET-01", machine_type="ventilator", is_active=True,
            model_name="VentPro-V500",
        )

    def test_create_validates_registry_and_dedupes_open_ticket(self) -> None:
        from core_db.services.tickets import create_ticket
        first = create_ticket(self.machine.machine_id, actor="operator", reason="alarm")
        second = create_ticket(self.machine.machine_id, actor="operator", reason="repeat alarm")
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(AgentLog.objects.filter(action_type="TICKET_CREATED").count(), 1)
        with self.assertRaises(NotFound):
            create_ticket("UNKNOWN")
        NetworkEquipment.objects.filter(pk=self.machine.pk).update(is_active=False)
        with self.assertRaises(Conflict):
            create_ticket(self.machine.machine_id)

    def test_valid_and_invalid_transitions_expose_server_matrix(self) -> None:
        from core_db.services.tickets import create_ticket, transition_ticket
        ticket = create_ticket(self.machine.machine_id)
        self.assertEqual(ticket.allowed_next_states, ["IN_PROGRESS", "CANCELLED"])
        with self.assertRaises(Conflict):
            transition_ticket(ticket.ticket_id, "RESOLVED")
        ticket = transition_ticket(ticket.ticket_id, "IN_PROGRESS", reason="started")
        self.assertEqual(ticket.allowed_next_states, ["RESOLVED", "CANCELLED"])
        with self.assertRaises(Conflict):
            transition_ticket(ticket.ticket_id, "OPEN")
        ticket = transition_ticket(ticket.ticket_id, "CANCELLED", reason="withdrawn")
        self.assertEqual(ticket.allowed_next_states, [])
        with self.assertRaises(Conflict):
            transition_ticket(ticket.ticket_id, "OPEN")
        self.assertEqual(AgentLog.objects.filter(action_type="TICKET_TRANSITION").count(), 2)

    def test_resolution_requires_note_without_readings(self) -> None:
        from core_db.services.tickets import create_ticket, transition_ticket
        ticket = create_ticket(self.machine.machine_id)
        ticket = transition_ticket(ticket.ticket_id, "IN_PROGRESS")
        with self.assertRaises(ValidationFailed):
            transition_ticket(ticket.ticket_id, "RESOLVED")
        ticket = transition_ticket(ticket.ticket_id, "RESOLVED", operator_note="No telemetry available")
        self.assertFalse(ticket.reassessment_possible)
        self.assertEqual(ticket.reassessment_note, "No telemetry available")

    def test_resolution_records_before_and_after_pof_with_readings(self) -> None:
        from core_db.services.tickets import create_ticket, transition_ticket
        ingest_reading(self.machine.machine_id, 1.0, 35.0, 3.0, source="device")
        ticket = create_ticket(self.machine.machine_id, pof=0.8)
        ticket = transition_ticket(ticket.ticket_id, "IN_PROGRESS")
        ticket = transition_ticket(ticket.ticket_id, "RESOLVED", reason="maintenance complete")
        self.assertTrue(ticket.reassessment_possible)
        self.assertEqual(ticket.reassessment_before_pof, 0.8)
        self.assertIsNotNone(ticket.reassessment_after_pof)
        self.assertEqual(ticket.status, "RESOLVED")


@skipUnless(connection.vendor == "postgresql", "Concurrent ticket race test requires PostgreSQL")
class TicketConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self) -> None:
        node = HospitalNetworkNode.objects.create(
            hospital_id="TICKET-RACE-HOME", name="Ticket Race Home", latitude=19.0, longitude=73.0,
        )
        self.machine = NetworkEquipment.objects.create(
            node=node, machine_id="TICKET-RACE-01", machine_type="ventilator",
        )

    def test_concurrent_creates_and_transitions_apply_once(self) -> None:
        from core_db.services.tickets import create_ticket, transition_ticket

        def create() -> str:
            close_old_connections()
            try:
                return create_ticket(self.machine.machine_id, actor="race", reason="race").ticket_id
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            created = list(pool.map(lambda _: create(), range(2)))
        self.assertEqual(len(set(created)), 1)
        ticket = transition_ticket(created[0], "IN_PROGRESS")

        def resolve() -> str:
            close_old_connections()
            try:
                transition_ticket(ticket.ticket_id, "RESOLVED", operator_note="race resolution")
                return "resolved"
            except Conflict:
                return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: resolve(), range(2)))
        self.assertEqual(outcomes.count("resolved"), 1)
        self.assertEqual(outcomes.count("conflict"), 1)
        self.assertEqual(MaintenanceTicket.objects.get(ticket_id=ticket.ticket_id).status, "RESOLVED")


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


class ApprovalGateTests(TestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(username="approver")
        self.node = HospitalNetworkNode.objects.create(
            hospital_id="APPROVAL-HOME", name="Approval Home", latitude=19, longitude=73, is_home=True
        )
        self.machine = NetworkEquipment.objects.create(
            node=self.node, machine_id="APPROVAL-01", machine_type="ventilator",
            model_name="VentPro-V500", category="ventilator",
        )

    def test_direct_mutation_requires_context(self) -> None:
        from core_db.services.maintenance import order_replacement_part
        with self.assertRaises(TypeError):
            order_replacement_part("P-1", "SUP-MEDPARTS")

    def test_dedupe_and_double_approve_execute_once(self) -> None:
        from core_db.services.approval import approve_action, propose_action
        first = propose_action("ORDER_PART", {"part_sku": "P-1", "supplier_id": "SUP-MEDPARTS",
                                              "machine_id": self.machine.machine_id, "quantity": 1},
                               machine_id=self.machine.machine_id)
        second = propose_action("ORDER_PART", {"quantity": 1, "supplier_id": "SUP-MEDPARTS",
                                               "machine_id": self.machine.machine_id, "part_sku": "P-1"},
                                machine_id=self.machine.machine_id)
        self.assertEqual(first.pk, second.pk)
        approve_action(first.pk, self.user)
        self.assertEqual(ProposedAction.objects.get(pk=first.pk).status, ProposedActionStatus.EXECUTED)
        with self.assertRaises(Conflict):
            approve_action(first.pk, self.user)

    def test_reject_expiry_and_slot_taken_failures(self) -> None:
        from core_db.services.approval import approve_action, propose_action, reject_action
        rejected = propose_action("SEND_ALERT", {"machine_id": self.machine.machine_id},
                                  machine_id=self.machine.machine_id)
        reject_action(rejected.pk, self.user, "not needed")
        with self.assertRaises(Conflict):
            approve_action(rejected.pk, self.user)

        expired = propose_action("SEND_ALERT", {"machine_id": "OTHER"}, machine_id="OTHER")
        ProposedAction.objects.filter(pk=expired.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(Conflict):
            approve_action(expired.pk, self.user)
        self.assertEqual(ProposedAction.objects.get(pk=expired.pk).status, ProposedActionStatus.EXPIRED)

        slot = TechnicianSchedule.objects.create(
            technician_id="TECH-1", technician_name="Tech", certifications=["VentPro-V500"],
            slot_start=timezone.now() + timedelta(hours=1), slot_end=timezone.now() + timedelta(hours=2),
        )
        proposal = propose_action("BOOK_TECHNICIAN", {
            "machine_id": self.machine.machine_id, "urgency_level": "URGENT",
        }, machine_id=self.machine.machine_id)
        TechnicianSchedule.objects.filter(pk=slot.pk).update(is_booked=True)
        approve_action(proposal.pk, self.user)
        self.assertEqual(ProposedAction.objects.get(pk=proposal.pk).status, ProposedActionStatus.FAILED)
        self.assertFalse(MaintenanceTicket.objects.filter(machine_id=self.machine.machine_id).exists())

    def test_tools_do_not_import_mutating_functions(self) -> None:
        import agents.tools as tools
        tree = ast.parse(open(tools.__file__, encoding="utf-8").read())
        forbidden = {"order_replacement_part", "schedule_certified_technician", "negotiate_patient_slot",
                     "reserve_backup", "dispatch_courier", "schedule_sterilization"}
        imported = {alias.name.rsplit(".", 1)[-1] for node in ast.walk(tree)
                    if isinstance(node, (ast.Import, ast.ImportFrom))
                    for alias in node.names}
        self.assertFalse(forbidden & imported)


@skipUnless(connection.vendor == "postgresql", "Concurrent row-lock test requires PostgreSQL")
class ApprovalConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def test_concurrent_approve_executes_once(self) -> None:
        from core_db.services.approval import approve_action, propose_action
        user = get_user_model().objects.create_user(username="concurrent-approver")
        action = propose_action("SEND_ALERT", {"machine_id": "CONCURRENT"})

        def approve() -> str:
            close_old_connections()
            try:
                approve_action(action.pk, user)
                return "executed"
            except Conflict:
                return "conflict"
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: approve(), range(2)))
        self.assertEqual(outcomes.count("executed"), 1)
        self.assertEqual(outcomes.count("conflict"), 1)
        self.assertEqual(ProposedAction.objects.get(pk=action.pk).status, ProposedActionStatus.EXECUTED)

# Create your tests here.
