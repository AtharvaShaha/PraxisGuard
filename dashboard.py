"""Streamlit mission-control dashboard for the local PraxisGuard demo."""
from pathlib import Path
from typing import Any

import pandas as pd
import requests
import streamlit as st

ROOT = Path(__file__).resolve().parent
CSV_PATH = ROOT / "live_sensor_stream.csv"
API_URL = "http://127.0.0.1:8000"
MACHINE_ID = "VENT-ICU-01"

st.set_page_config(page_title="PraxisGuard Mission Control", page_icon="PG", layout="wide")
st.markdown("""
<style>
.stApp { background: #101820; color: #e8f0f2; }
[data-testid="stMetricValue"] { color: #65d6c2; }
.console { background: #17252b; border: 1px solid #2f4850; padding: 12px 16px; border-radius: 6px; }
.muted { color: #9fb2b5; font-size: 0.9rem; }
</style>
""", unsafe_allow_html=True)


def load_stream() -> pd.DataFrame:
    if not CSV_PATH.exists():
        return pd.DataFrame()
    try:
        frame = pd.read_csv(CSV_PATH)
        aliases = {"vibration": "vibration_mm_s", "temperature": "temperature_c", "pressure": "pressure_kpa"}
        for source, target in aliases.items():
            if target not in frame.columns and source in frame.columns:
                frame[target] = frame[source]
        for column in ("vibration_mm_s", "temperature_c", "pressure_kpa"):
            if column not in frame.columns:
                frame[column] = 0.0
        frame["timestamp"] = pd.to_datetime(frame.get("timestamp"), errors="coerce")
        return frame.dropna(subset=["timestamp"]).sort_values("timestamp")
    except (OSError, ValueError, pd.errors.ParserError):
        return pd.DataFrame()


def fetch(path: str, **kwargs: Any) -> tuple[Any, str | None]:
    try:
        response = requests.get(f"{API_URL}{path}", timeout=2, **kwargs)
        response.raise_for_status()
        return response.json(), None
    except requests.RequestException as exc:
        return None, str(exc)


def status_color(status: str) -> str:
    return {"NORMAL": "#65d6c2", "WARNING": "#f2c14e", "CRITICAL": "#f28f3b", "EMERGENCY": "#ed6a5a"}.get(status, "#b8c7c9")


st.title("PraxisGuard Mission Control")
st.caption("Predictive maintenance demonstration | Primary machine: VENT-ICU-01")
frame = load_stream()
if "machine_id" not in frame.columns or MACHINE_ID not in set(frame.get("machine_id", [])):
    api_rows, _ = fetch(f"/api/telemetry/{MACHINE_ID}?limit=120")
    if api_rows:
        frame = pd.DataFrame(api_rows)
left, right = st.columns([1.35, 1], gap="large")

with left:
    st.subheader("Sensor Monitoring")
    machine_frame = frame[frame["machine_id"] == MACHINE_ID] if not frame.empty and "machine_id" in frame else frame
    if machine_frame.empty:
        st.info("Waiting for sensor data in live_sensor_stream.csv")
    else:
        latest = machine_frame.iloc[-1]
        metrics = st.columns(4)
        metrics[0].metric("Machine", MACHINE_ID)
        metrics[1].metric("Vibration", f"{latest['vibration_mm_s']:.2f} mm/s")
        metrics[2].metric("Temperature", f"{latest['temperature_c']:.1f} C")
        metrics[3].metric("Pressure", f"{latest['pressure_kpa']:.2f} kPa")
        chart = machine_frame.set_index("timestamp")[["vibration_mm_s", "temperature_c", "pressure_kpa"]].tail(120)
        st.line_chart(chart, height=300)
        st.dataframe(machine_frame.tail(12).sort_values("timestamp", ascending=False), use_container_width=True, hide_index=True)

        logs, error = fetch(f"/api/logs?machine_id={MACHINE_ID}&limit=50")
        latest_log = logs[0] if logs else None
        if latest_log:
            risk = latest_log.get("risk_score")
            st.metric("Latest PoF", f"{float(risk):.2f}" if risk is not None else "pending", latest_log.get("status", ""))
        elif error:
            st.caption("PoF is available after the FastAPI service connects.")

with right:
    st.subheader("Agent Console")
    if st.button("Run PraxisGuard Analysis", type="primary", use_container_width=True):
        try:
            response = requests.post(f"{API_URL}/api/run_crew", json={"machine_id": MACHINE_ID}, timeout=3)
            response.raise_for_status()
            st.success("Analysis started. Refresh the console to see decisions.")
        except requests.RequestException as exc:
            st.error(f"FastAPI unavailable: {exc}")

    logs, error = fetch(f"/api/logs?machine_id={MACHINE_ID}&limit=50")
    if error:
        st.warning("Agent Console is offline. Sensor monitoring remains available from the local CSV.")
    elif not logs:
        st.info("No agent activity yet.")
    else:
        for item in logs:
            status = item.get("status", "UNKNOWN")
            color = status_color(status)
            st.markdown(
                f'<div class="console"><b style="color:{color}">{status}</b> '
                f'<span class="muted">{item.get("agent_name", "SYSTEM")} | {item.get("action_type", "")}</span><br>'
                f'{item.get("recommendation", "")}<br><span class="muted">{item.get("timestamp", "")}</span></div>',
                unsafe_allow_html=True,
            )

st.caption("Prototype thresholds are deterministic demonstration settings, not clinical guidance.")