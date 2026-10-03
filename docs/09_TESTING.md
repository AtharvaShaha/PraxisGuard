# 09_TESTING.md: Deterministic Evaluation

To ensure the judging demo is flawless, PraxisGuard uses deterministic mocking.

1. **Data Seeding:** Run `python manage.py seed_praxis_data --reset` before every demo to reset tables[cite: 14].
2. **Sensor Simulation:** Run `python hackathon_core/manage.py simulate --machines all
   --interval 5 --duration 60 --seed 42`. The database is the sole telemetry owner;
   readings are generated only for active home-fleet registry machines. A restart adds
   current samples only and never backfills or duplicates historical rows. Remove old
   simulator data with `python manage.py cleanup_simulated_readings 30`.
3. **Mock Services:** External dependencies (hospital networks, couriers) are pure functions generating repeatable outputs based on SHA-256 derived randomness (see `mock_services.py`)[cite: 13].
4. **Alerts:** If `N8N_WEBHOOK_URL` is empty, nurse alerts fail gracefully as an `ALERT_DRY_RUN` in the logs[cite: 15].