# 03_DATABASE.md: PraxisGuard Data Model

**Store:** PostgreSQL (NeonDB) via Django ORM (`core_db`). FastAPI and CrewAI tools access models directly after `django.setup()`.

## Tables
* **`SensorReading`**: Telemetry history (`machine_id`, `vibration_mm_s`, `temperature_c`, `pressure_kpa`, `timestamp`)[cite: 16].
* **`AgentLog`**: Append-only audit trail (`agent_name`, `action_type`, `machine_id`, `status`, `risk_score`, `recommendation`)[cite: 16, 17].
* **`HospitalNetworkNode` & `NetworkEquipment`**: The hospital network and the
  single machine registry for the Contingency Agent. Equipment includes
  `category`, `ward_id`, `is_active`, and `registered_source` (`seed`,
  `backfill`, or `manual`). The configured home node owns the protected home
  fleet; only active, certified equipment at non-home nodes is eligible for
  backup search or reservation.
* **`SparePartInventory` & `PartOrder`**: On-hand spare parts and transit tracking[cite: 16, 17].
* **`TechnicianSchedule` & `MaintenanceTicket`**: Technician calendar slots and active tickets tying logistics together[cite: 16, 17].

## Concurrency Rules
* `TechnicianSchedule` and `NetworkEquipment` writes use `transaction.atomic()` + `select_for_update()` to prevent double-booking[cite: 17].
* `AgentLog` is strictly append-only[cite: 17].

## Registry maintenance

* `python manage.py backfill_machines` registers distinct telemetry machine IDs
  missing from the registry at `PRAXIS_HOME_HOSPITAL_ID`. It is idempotent and
  stops without writes when the home node cannot be resolved.
* `python manage.py verify_machine_refs` is read-only and reports orphan
  telemetry readings plus counts per machine.

The simulator does not own a CSV. `live_sensor_stream.csv` has no dashboard or
simulator consumer; ORM telemetry is the single source of truth.