# 07_DESIGN_SYSTEM.md: Streamlit Dashboard UI

**Theme:** High-contrast Dark Mode (Midnight Blue `#0f172a` backgrounds, Neon Blue/Emerald accents).
**Layout:** 3-Column "Bento Grid" Mission Control.

## Columns
* **Col 1 (Telemetry):** Live gauge dials for vibration/temperature and a line chart of the CSV sensor stream.
* **Col 2 (Agent Console):** A scrolling terminal-like feed tailing the `AgentLog` table. Displays agent thought processes and decisions.
* **Col 3 (Logistics Map):** A visual summary of technician dispatch status, part transit trackers, and affiliated hospital status.

**Demo Element:** Include a prominent "Trigger Emergency Breakdown" button to force a high PoF and immediately activate the Contingency Agent.