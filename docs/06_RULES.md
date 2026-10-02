# 06_RULES.md: Development Constraints

1. **Direct ORM Access (Option B):** CrewAI tools must import and use Django models directly (`AgentLog.objects.create(...)`). Do not make HTTP requests to your own API[cite: 10, 15].
2. **Sync vs. Async:** Django ORM is synchronous. CrewAI tools must be synchronous. FastAPI endpoints triggering the crew must use `BackgroundTasks` wrapping a synchronous function[cite: 13, 15].
3. **Tool Error Boundaries:** Tools must never raise exceptions into the agent loop. Use a `@_safe` decorator to catch exceptions and return a JSON string `{"ok": false, "error": "...", "retryable": true}` so the agent can self-correct[cite: 15].
4. **Audit Logging:** Every state-changing tool call must append a row to `AgentLog`[cite: 15].