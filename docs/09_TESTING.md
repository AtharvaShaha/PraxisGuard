# 09_TESTING.md: Deterministic Evaluation

To ensure the judging demo is flawless, PraxisGuard uses deterministic mocking.

1. **Data Seeding:** Run `python manage.py seed_praxis_data --reset` before every demo to reset tables[cite: 14].
2. **Sensor Simulation:** `live_sensor_stream.csv` provides predictable telemetry[cite: 4, 15].
3. **Mock Services:** External dependencies (hospital networks, couriers) are pure functions generating repeatable outputs based on SHA-256 derived randomness (see `mock_services.py`)[cite: 13].
4. **Alerts:** If `N8N_WEBHOOK_URL` is empty, nurse alerts fail gracefully as an `ALERT_DRY_RUN` in the logs[cite: 15].