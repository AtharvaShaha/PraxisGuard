"""PraxisGuard data layer (Django ORM, PostgreSQL / NeonDB).

Tables
------
Telemetry & audit : SensorReading, AgentLog
Contingency       : HospitalNetworkNode, NetworkEquipment
Logistics         : SparePartInventory, PartOrder, TechnicianSchedule, MaintenanceTicket

NOTE: SensorReading below is the *assumed* shape. If your existing model differs,
keep your field names and only add what is missing (all new fields have defaults).
"""
import uuid

from django.db import models
from django.utils import timezone


# --------------------------------------------------------------------------- #
# Shared enums
# --------------------------------------------------------------------------- #
class Severity(models.TextChoices):
    NORMAL = "NORMAL", "Normal"
    WARNING = "WARNING", "Warning (PoF >= 0.70)"
    CRITICAL = "CRITICAL", "Critical (PoF >= 0.85)"
    EMERGENCY = "EMERGENCY", "Emergency (PoF >= 0.95 / shutdown)"


class AgentName(models.TextChoices):
    SENSOR = "SENSOR", "Sensor Agent"
    LOGISTICS = "LOGISTICS", "Logistics Agent"
    CONTINGENCY = "CONTINGENCY", "Contingency Agent"
    SYSTEM = "SYSTEM", "System"


class AgentRunStatus(models.TextChoices):
    QUEUED = "QUEUED", "Queued"
    RUNNING = "RUNNING", "Running"
    COMPLETED = "COMPLETED", "Completed"
    FAILED = "FAILED", "Failed"
    TIMED_OUT = "TIMED_OUT", "Timed out"


class AgentRunMode(models.TextChoices):
    LLM = "LLM", "LLM"
    DETERMINISTIC = "DETERMINISTIC", "Deterministic"


# --------------------------------------------------------------------------- #
# Telemetry & audit
# --------------------------------------------------------------------------- #
class SensorReading(models.Model):
    class Source(models.TextChoices):
        SIMULATED = "simulated", "Simulated"
        DEVICE = "device", "Device"

    machine_id = models.CharField(max_length=100, db_index=True)
    machine_model = models.CharField(max_length=100, blank=True, default="")
    ward_id = models.CharField(max_length=50, blank=True, default="")
    vibration_mm_s = models.FloatField()
    temperature_c = models.FloatField()
    pressure_kpa = models.FloatField()
    error_code = models.CharField(max_length=32, blank=True, default="")
    source = models.CharField(max_length=9, choices=Source.choices, default=Source.DEVICE)
    timestamp = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["machine_id", "-timestamp"])]

    def __str__(self) -> str:
        return f"{self.machine_id} @ {self.timestamp:%H:%M:%S}"


class AgentLog(models.Model):
    """Append-only audit trail. Every tool call and agent decision lands here;
    the Streamlit 'Agent Console' simply tails this table."""

    # --- original columns (unchanged) ---
    machine_id = models.CharField(max_length=100)
    status = models.CharField(max_length=50)
    risk_score = models.FloatField()
    recommendation = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    # --- new columns (defaults keep existing NeonDB rows valid) ---
    agent_name = models.CharField(
        max_length=20, choices=AgentName.choices, default=AgentName.SYSTEM
    )
    action_type = models.CharField(max_length=64, blank=True, default="")
    details = models.JSONField(default=dict, blank=True)
    run = models.ForeignKey(
        "AgentRun", null=True, blank=True, on_delete=models.PROTECT, related_name="logs"
    )

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["machine_id", "-timestamp"]),
            models.Index(fields=["agent_name", "-timestamp"]),
        ]

    def __str__(self) -> str:
        return f"[{self.agent_name}] {self.machine_id} - {self.status}"

    def save(self, *args, **kwargs):
        if self.pk and not self._state.adding:
            raise RuntimeError("AgentLog is append-only")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AgentLog is append-only")


class AgentRun(models.Model):
    run_id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    machine = models.ForeignKey(
        "NetworkEquipment", to_field="machine_id", db_column="machine_id",
        on_delete=models.PROTECT, related_name="agent_runs",
    )
    status = models.CharField(max_length=12, choices=AgentRunStatus.choices, default=AgentRunStatus.QUEUED)
    mode = models.CharField(max_length=13, choices=AgentRunMode.choices)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    result = models.JSONField(default=dict, blank=True)
    requested_by = models.CharField(max_length=150, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["machine"],
                condition=models.Q(status__in=["QUEUED", "RUNNING"]),
                name="one_active_agent_run_per_machine",
            )
        ]
        ordering = ["-created_at"]


class AgentRunStep(models.Model):
    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="steps")
    sequence = models.PositiveIntegerField()
    agent_name = models.CharField(max_length=50)
    task = models.CharField(max_length=200)
    tool_name = models.CharField(max_length=100, blank=True, default="")
    status = models.CharField(max_length=20)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    input_summary = models.TextField(blank=True, default="")
    output_summary = models.TextField(blank=True, default="")
    error = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["run", "sequence"], name="unique_agent_run_step_sequence")
        ]


# --------------------------------------------------------------------------- #
# Contingency Agent: mutual-aid network
# --------------------------------------------------------------------------- #
class HospitalNetworkNode(models.Model):
    class ApiStatus(models.TextChoices):
        ONLINE = "ONLINE", "Online"
        DEGRADED = "DEGRADED", "Degraded"
        OFFLINE = "OFFLINE", "Offline"

    hospital_id = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=200)
    city = models.CharField(max_length=100, blank=True, default="")
    latitude = models.FloatField()
    longitude = models.FloatField()
    is_home = models.BooleanField(default=False, help_text="The hospital PraxisGuard protects.")
    is_affiliated = models.BooleanField(default=True)
    api_status = models.CharField(
        max_length=10, choices=ApiStatus.choices, default=ApiStatus.ONLINE
    )
    contact_phone = models.CharField(max_length=30, blank=True, default="")

    def __str__(self) -> str:
        return f"{self.hospital_id} ({self.name})"


class NetworkEquipment(models.Model):
    class Category(models.TextChoices):
        VENTILATOR = "ventilator", "Ventilator"
        IMAGING = "imaging", "Imaging"
        INFUSION_PUMP = "infusion_pump", "Infusion pump"
        PATIENT_MONITOR = "patient_monitor", "Patient monitor"
        OTHER = "other", "Other"

    class RegisteredSource(models.TextChoices):
        SEED = "seed", "Seed"
        BACKFILL = "backfill", "Backfill"
        MANUAL = "manual", "Manual"

    class Status(models.TextChoices):
        AVAILABLE = "AVAILABLE", "Available"
        IN_USE = "IN_USE", "In use"
        RESERVED = "RESERVED", "Reserved"
        MAINTENANCE = "MAINTENANCE", "Maintenance"

    node = models.ForeignKey(
        HospitalNetworkNode, on_delete=models.CASCADE, related_name="equipment"
    )
    machine_id = models.CharField(max_length=100, unique=True)
    machine_type = models.CharField(max_length=50, db_index=True)  # e.g. "ventilator"
    model_name = models.CharField(max_length=100, blank=True, default="")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE)
    is_certified = models.BooleanField(default=True)
    category = models.CharField(
        max_length=20, choices=Category.choices, blank=True, default=""
    )
    ward_id = models.CharField(max_length=50, blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    registered_source = models.CharField(
        max_length=10, choices=RegisteredSource.choices, default=RegisteredSource.MANUAL
    )
    last_sterilized_at = models.DateTimeField(null=True, blank=True)
    reserved_for = models.CharField(max_length=100, blank=True, default="")
    reserved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["node", "machine_type"]),
            models.Index(fields=["machine_type", "status"]),
            models.Index(fields=["is_active"]),
        ]

    def __str__(self) -> str:
        return f"{self.machine_id} @ {self.node.hospital_id} [{self.status}]"


# --------------------------------------------------------------------------- #
# Logistics Agent: parts, orders, technicians, tickets
# --------------------------------------------------------------------------- #
class SparePartInventory(models.Model):
    part_sku = models.CharField(max_length=64)
    part_name = models.CharField(max_length=200)
    machine_model = models.CharField(max_length=100)
    quantity_on_hand = models.PositiveIntegerField(default=0)
    reorder_threshold = models.PositiveIntegerField(default=1)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    preferred_supplier_id = models.CharField(max_length=50, blank=True, default="")
    warehouse_location = models.CharField(max_length=100, blank=True, default="")

    class Meta:
        unique_together = [("machine_model", "part_sku")]

    def __str__(self) -> str:
        return f"{self.part_sku} x{self.quantity_on_hand} ({self.machine_model})"


class PartOrder(models.Model):
    class Status(models.TextChoices):
        ORDERED = "ORDERED", "Ordered"
        IN_TRANSIT = "IN_TRANSIT", "In transit"
        DELIVERED = "DELIVERED", "Delivered"
        CANCELLED = "CANCELLED", "Cancelled"

    order_id = models.CharField(max_length=40, unique=True)
    part_sku = models.CharField(max_length=64)
    supplier_id = models.CharField(max_length=50)
    machine_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    quantity = models.PositiveIntegerField(default=1)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ORDERED)
    eta = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.order_id} {self.part_sku} [{self.status}]"


class TechnicianSchedule(models.Model):
    technician_id = models.CharField(max_length=50, db_index=True)
    technician_name = models.CharField(max_length=100)
    certifications = models.JSONField(default=list, blank=True)  # list of machine_model strings
    slot_start = models.DateTimeField(db_index=True)
    slot_end = models.DateTimeField()
    is_booked = models.BooleanField(default=False)
    booked_for_machine = models.CharField(max_length=100, blank=True, default="")
    urgency = models.CharField(max_length=10, blank=True, default="")
    booked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["slot_start"]
        unique_together = [("technician_id", "slot_start")]

    def __str__(self) -> str:
        state = "BOOKED" if self.is_booked else "free"
        return f"{self.technician_name} {self.slot_start:%d %b %H:%M} [{state}]"


class MaintenanceTicket(models.Model):
    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        RESOLVED = "RESOLVED", "Resolved"
        CANCELLED = "CANCELLED", "Cancelled"

    ticket_id = models.CharField(max_length=40, unique=True)
    machine_id = models.CharField(max_length=100, db_index=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.WARNING)
    pof = models.FloatField(default=0.0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    ward_id = models.CharField(max_length=50, blank=True, default="")
    bed_id = models.CharField(max_length=50, blank=True, default="")
    technician_slot = models.ForeignKey(
        TechnicianSchedule, null=True, blank=True, on_delete=models.SET_NULL, related_name="tickets"
    )
    part_order = models.ForeignKey(
        PartOrder, null=True, blank=True, on_delete=models.SET_NULL, related_name="tickets"
    )
    patient_window_start = models.DateTimeField(null=True, blank=True)
    patient_window_end = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default="")
    reassessment_before_pof = models.FloatField(null=True, blank=True)
    reassessment_after_pof = models.FloatField(null=True, blank=True)
    reassessment_possible = models.BooleanField(null=True, blank=True)
    reassessment_note = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["machine_id"],
                condition=models.Q(status__in=["OPEN", "IN_PROGRESS"]),
                name="one_open_ticket_per_machine",
            )
        ]

    @property
    def allowed_next_states(self) -> list[str]:
        return {
            self.Status.OPEN: [self.Status.IN_PROGRESS, self.Status.CANCELLED],
            self.Status.IN_PROGRESS: [self.Status.RESOLVED, self.Status.CANCELLED],
            self.Status.RESOLVED: [],
            self.Status.CANCELLED: [],
        }[self.status]

    def __str__(self) -> str:
        return f"{self.ticket_id} {self.machine_id} [{self.status}]"


class ProposedActionStatus(models.TextChoices):
    PENDING = "PENDING", "Pending"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    EXECUTED = "EXECUTED", "Executed"
    FAILED = "FAILED", "Failed"
    EXPIRED = "EXPIRED", "Expired"


class ProposedActionType(models.TextChoices):
    ORDER_PART = "ORDER_PART", "Order part"
    BOOK_TECHNICIAN = "BOOK_TECHNICIAN", "Book technician"
    NEGOTIATE_PATIENT_SLOT = "NEGOTIATE_PATIENT_SLOT", "Negotiate patient slot"
    RESERVE_BACKUP = "RESERVE_BACKUP", "Reserve backup"
    DISPATCH_COURIER = "DISPATCH_COURIER", "Dispatch courier"
    SCHEDULE_STERILIZATION = "SCHEDULE_STERILIZATION", "Schedule sterilization"
    SEND_ALERT = "SEND_ALERT", "Send alert"


class ProposedAction(models.Model):
    """A durable, idempotent approval envelope for one state-changing action."""

    machine_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    action_type = models.CharField(max_length=32, choices=ProposedActionType.choices)
    params = models.JSONField(default=dict)
    status = models.CharField(
        max_length=9, choices=ProposedActionStatus.choices,
        default=ProposedActionStatus.PENDING,
    )
    idempotency_key = models.CharField(max_length=64, unique=True)
    is_simulated = models.BooleanField(default=True)
    decided_by = models.ForeignKey(
        "auth.User", null=True, blank=True, on_delete=models.PROTECT, related_name="decided_actions"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    reject_reason = models.TextField(blank=True, default="")
    result = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    expires_at = models.DateTimeField(db_index=True)
    run = models.ForeignKey(
        "AgentRun", null=True, blank=True, on_delete=models.PROTECT, related_name="proposed_actions"
    )
    ticket = models.ForeignKey(
        MaintenanceTicket, null=True, blank=True, on_delete=models.PROTECT, related_name="proposed_actions"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]