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
