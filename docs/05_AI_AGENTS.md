# 05_AI_AGENTS.md: CrewAI Configuration

**LLM:** Google Gemini (`gemini-1.5-flash` or `gemini-1.5-pro`)[cite: 4, 5].

## Agent 1: Sensor Agent
* **Role:** Predictive Maintenance Analyst.
* **Tools:** `read_sensor_window`, `calculate_failure_probability`[cite: 15].
* **Logic:** Calculates 72h PoF. If PoF >= 0.70 (Warning), hands off to Logistics. If PoF >= 0.95 (Emergency), hands off to Contingency[cite: 15].

## Agent 2: Logistics Agent
* **Role:** Hospital Supply Chain Orchestrator.
* **Tools:** `check_parts_inventory`, `order_replacement_part`, `schedule_certified_technician`, `negotiate_patient_slot`, `commit_agent_decision`[cite: 15].

## Agent 3: Contingency Agent
* **Role:** Emergency Mutual-Aid Dispatcher.
* **Tools:** `query_affiliated_hospitals_api`, `reserve_backup_equipment`, `dispatch_medical_courier`, `schedule_rapid_sterilization_protocol`, `send_charge_nurse_alert`, `commit_agent_decision`[cite: 15].