# 03_DATABASE.md: PraxisGuard Data Model

**Store:** PostgreSQL (NeonDB) via Django ORM (`core_db`). FastAPI and CrewAI tools access models directly after `django.setup()`.

## Tables
* **`SensorReading`**: Telemetry history (`machine_id`, `vibration_mm_s`, `temperature_c`, `pressure_kpa`, `timestamp`)[cite: 16].
* **`AgentLog`**: Append-only audit trail (`agent_name`, `action_type`, `machine_id`, `status`, `risk_score`, `recommendation`)[cite: 16, 17].
* **`HospitalNetworkNode` & `NetworkEquipment`**: Affiliated hospitals and backup machines for the Contingency Agent[cite: 16, 17].
* **`SparePartInventory` & `PartOrder`**: On-hand spare parts and transit tracking[cite: 16, 17].
* **`TechnicianSchedule` & `MaintenanceTicket`**: Technician calendar slots and active tickets tying logistics together[cite: 16, 17].

## Concurrency Rules
* `TechnicianSchedule` and `NetworkEquipment` writes use `transaction.atomic()` + `select_for_update()` to prevent double-booking[cite: 17].
* `AgentLog` is strictly append-only[cite: 17].