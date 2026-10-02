# 01_PRD.md: Product Requirements Document

**Product Name:** PraxisGuard
**Objective:** Eliminate critical hospital equipment downtime (e.g., ICU ventilators) by replacing reactive repairs with a proactive, multi-agent AI system.
**Target Audience:** Hospital Administrators, BioMed Technicians, ICU Charge Nurses.

## Core Problem
When life-saving equipment fails, maintenance is reactive. Delays in sourcing parts or finding backup machines result in critical care disruption[cite: 6]. 

## The Solution: 3 Autonomous Agents
1. **Sensor Agent:** Predicts failure (PoF) 72 hours in advance using IoT telemetry[cite: 6].
2. **Logistics Agent:** Autonomously orders parts and schedules technicians before the machine breaks[cite: 6].
3. **Contingency Agent:** Re-routes patients or dispatches backup equipment via a mutual-aid hospital network if catastrophic failure occurs[cite: 6].

## Hackathon Evaluation Focus
* **Implementation:** Clean Hybrid Monorepo architecture (Django + FastAPI).
* **Impact & Business Value:** Real-time dashboards showing downtime averted and automated logistics.
* **Innovation:** Agent-to-Agent handoffs and direct ORM integration.
* **Completeness:** Fully working UI, API, and database loop.