# 04_API_SPEC.md: FastAPI Endpoints

**Base URL:** `http://127.0.0.1:8000`

## Endpoints

### `POST /api/run_crew`
* **Purpose:** Triggers the CrewAI graph.
* **Payload:** `{"machine_id": "VENT-ICU-01"}`
* **Execution:** Must use FastAPI `BackgroundTasks` calling a standard synchronous `def` to avoid Django `SynchronousOnlyOperation` errors[cite: 13, 15].
* **Returns:** `{"status": "started", "machine_id": "...", "run_id": "..."}`

### `GET /api/logs`
* **Purpose:** Polled by Streamlit to feed the Agent Console.
* **Query Params:** `?limit=50`
* **Returns:** Array of recent `AgentLog` entries, serialized to JSON.

### `GET /api/telemetry/{machine_id}`
* **Purpose:** Fetches the latest sliding window of IoT data for visualization.

### Maintenance tickets
* `POST /api/maintenance` creates or returns the existing open ticket for an active
  registered machine.
* `GET /api/maintenance` and `GET /api/maintenance/{ticket_id}` include
  `allowed_next_states` and reassessment details.
* `POST /api/maintenance/{ticket_id}/transition` applies the server-side lifecycle:
  `OPEN -> IN_PROGRESS -> RESOLVED`, with `CANCELLED` allowed from `OPEN` or
  `IN_PROGRESS`. Resolving with unavailable telemetry requires `operator_note`.