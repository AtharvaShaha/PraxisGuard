# Architecture decisions

## Canonical Python layout

The supported implementations are [`hackathon_core/agents/`](../hackathon_core/agents/)
and [`hackathon_core/run_api.py`](../hackathon_core/run_api.py).

The root-level [`agents.py`](../agents.py) and [`api.py`](../api.py) remain thin
compatibility shims. Each emits a `DeprecationWarning` and re-exports the
canonical objects so existing scripts do not break.

Removal condition: remove both shims after all downstream scripts, deployment
commands, and external consumers import the canonical package paths, and a
repository-wide search finds no legacy imports.

## Machine registry and home-vs-partner equipment

`NetworkEquipment` is the single machine registry. `SensorReading.machine_id`
is telemetry only and is not a second inventory. Seeded machines are registered
with `registered_source=seed`; telemetry-only IDs can be safely registered at
the configured home node by `backfill_machines` with
`registered_source=backfill`.

The home node is the node whose `HospitalNetworkNode.is_home` is true (resolved
by `PRAXIS_HOME_HOSPITAL_ID`). Its equipment is the protected home fleet and
cannot be selected or reserved as backup. Backup search and reservation are
restricted to active, certified, available equipment at non-home affiliated
nodes. This keeps mutual-aid inventory separate from the machines PraxisGuard
is protecting.
