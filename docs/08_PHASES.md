# 08_PHASES.md: Hackathon Milestones

* **Phase 1 (Data & Architecture):** Initialize Supabase/NeonDB, run Django migrations, seed deterministic data (`python manage.py seed_praxis_data`)[cite: 14, 17].
* **Phase 2 (Tooling):** Implement `tools.py` and `mock_services.py` with direct ORM integration[cite: 13, 15].
* **Phase 3 (CrewAI Graph):** Wire the 3 agents together in `crew.py` ensuring proper task sequencing.
* **Phase 4 (API Integration):** Build `run_api.py` to bridge FastAPI and Django via `django.setup()`[cite: 9].
* **Phase 5 (Mission Control):** Build `dashboard.py` in Streamlit to visualize the backend.