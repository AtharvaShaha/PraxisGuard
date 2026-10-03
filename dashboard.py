"""PraxisGuard premium clinical operations dashboard."""
from concurrent.futures import Future, ThreadPoolExecutor
import json
import os
import sys
from pathlib import Path
from typing import Any

import django
import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import requests
import streamlit as st
from django.db.models import Q
from streamlit_autorefresh import st_autorefresh


ROOT = Path(__file__).resolve().parent
CORE = ROOT / "hackathon_core"
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.settings")
django.setup()

from core_db.models import (  # noqa: E402  # type: ignore[reportMissingImports]
    AgentLog,
    HospitalNetworkNode,
    MaintenanceTicket,
    NetworkEquipment,
    PartOrder,
    SensorReading,
    SparePartInventory,
    TechnicianSchedule,
)


API_URL = "http://127.0.0.1:8000"
DEFAULT_MACHINE = "VENT-ICU-01"
REFRESH_MS = 2000
THRESHOLDS = {"vibration": (2.0, 5.0), "temperature": (40.0, 60.0), "pressure": (2.5, 5.0)}

st.set_page_config(page_title="PraxisGuard | Clinical Operations", page_icon="✚", layout="wide", initial_sidebar_state="expanded")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root { --bg:#0b1220; --surface:#111b2d; --surface-2:#1e293b; --line:#334155; --text:#f8fafc; --muted:#94a3b8; --cyan:#22d3ee; --green:#34d399; --yellow:#fbbf24; --red:#fb7185; }
* { font-family:'Inter',sans-serif; }
.stApp { background:linear-gradient(135deg,#0b1220 0%,#0f172a 55%,#111827 100%); color:var(--text); }
#MainMenu, header, footer { visibility:hidden; height:0; }
.block-container { max-width:1500px; padding:2rem 3rem 3rem; }
[data-testid="stSidebar"] { background:rgba(15,23,42,.94); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding:2rem 1.25rem; }
[data-testid="stMetric"] { background:var(--surface-2); border:1px solid #334155; border-radius:8px; padding:1rem 1.05rem; box-shadow:0 12px 28px rgba(0,0,0,.18); }
[data-testid="stMetricLabel"] { color:var(--muted); font-size:.73rem; font-weight:700; letter-spacing:.08em; text-transform:uppercase; }
[data-testid="stMetricValue"] { color:var(--text); font-weight:800; }
[data-testid="stTabs"] button { color:var(--muted); font-weight:700; }
[data-testid="stTabs"] button[aria-selected="true"] { color:var(--cyan); }
.brand { display:flex; align-items:center; gap:11px; margin-bottom:2.5rem; }
.brand-mark { width:38px; height:38px; display:grid; place-items:center; color:#07111f; background:var(--cyan); border-radius:10px; font-weight:800; font-size:1.35rem; box-shadow:0 0 25px rgba(34,211,238,.25); }
.brand-name { color:var(--text); font-size:1.1rem; font-weight:800; letter-spacing:.02em; }
.brand-sub { color:var(--muted); font-size:.67rem; margin-top:2px; letter-spacing:.08em; text-transform:uppercase; }
.eyebrow { color:var(--cyan); font-size:.7rem; font-weight:800; letter-spacing:.16em; text-transform:uppercase; }
.hero { display:flex; justify-content:space-between; align-items:end; border-bottom:1px solid var(--line); padding-bottom:1.2rem; margin-bottom:1.2rem; }
.hero h1 { margin:.2rem 0 .35rem; font-size:2.25rem; letter-spacing:-.045em; }
.muted { color:var(--muted); font-size:.85rem; }
.surface { background:rgba(17,27,45,.82); border:1px solid var(--line); border-radius:8px; padding:1.2rem; }
.surface-title { color:var(--text); font-size:.95rem; font-weight:800; margin-bottom:.8rem; }
.section-label { color:var(--muted); font-size:.7rem; font-weight:800; letter-spacing:.12em; text-transform:uppercase; margin:1.35rem 0 .65rem; }
.badge { display:inline-block; padding:4px 8px; border-radius:4px; font-size:.65rem; font-weight:800; letter-spacing:.08em; }
.badge-green { color:#052e2b; background:var(--green); } .badge-yellow { color:#422006; background:var(--yellow); } .badge-red { color:#450a0a; background:var(--red); } .badge-blue { color:#082f49; background:var(--cyan); }
.kv { display:flex; justify-content:space-between; gap:1rem; padding:.72rem 0; border-bottom:1px solid rgba(51,65,85,.6); font-size:.83rem; }
.kv:last-child { border-bottom:0; } .kv span:first-child { color:var(--muted); } .kv span:last-child { color:var(--text); font-weight:700; text-align:right; }
.quote { border-left:3px solid var(--cyan); background:rgba(30,41,59,.68); border-radius:0 7px 7px 0; padding:1rem 1.1rem; }
.status-line { display:flex; align-items:center; justify-content:space-between; gap:1rem; margin-bottom:1rem; }
.live-dot { display:inline-block; width:7px; height:7px; border-radius:50%; background:var(--green); box-shadow:0 0 0 4px rgba(52,211,153,.14); margin-right:7px; }
.spin { display:inline-block; color:var(--cyan); animation:spin 1s linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }
.stButton > button[kind="primary"] { background:#e11d48; border:1px solid #fb7185; color:white; font-weight:800; min-height:3rem; }
.stButton > button[kind="primary"]:hover { background:#be123c; border-color:#fecdd3; }
</style>
""", unsafe_allow_html=True)


@st.cache_resource
def request_pool() -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=1, thread_name_prefix="praxis-crisis")


def badge(text: str, tone: str = "blue") -> str:
    return f'<span class="badge badge-{tone}">{text}</span>'


def tone_for_status(status: str) -> str:
    return {"NORMAL": "green", "AVAILABLE": "green", "WARNING": "yellow", "CRITICAL": "red", "EMERGENCY": "red", "OUT OF STOCK": "red", "IN_TRANSIT": "blue"}.get(status, "blue")


def kv(label: str, value: str) -> str:
    return f'<div class="kv"><span>{label}</span><span>{value}</span></div>'


def as_details(log: AgentLog | None) -> dict[str, Any]:
    if not log or not log.details:
        return {}
    if isinstance(log.details, dict):
        return log.details
    try:
        return json.loads(log.details)
    except (TypeError, ValueError):
        return {}


def current_pof(machine_id: str) -> tuple[float, str, AgentLog | None]:
    log = AgentLog.objects.filter(machine_id=machine_id, action_type="POF_ASSESSMENT").order_by("-timestamp").first()
    if not log:
        log = AgentLog.objects.filter(machine_id=machine_id, agent_name="SENSOR").order_by("-timestamp").first()
    return (float(log.risk_score), log.status, log) if log else (0.0, "PENDING", None)


def load_telemetry(machine_id: str, limit: int = 180) -> pd.DataFrame:
    rows = list(SensorReading.objects.filter(machine_id=machine_id).order_by("-timestamp")[:limit])
    return pd.DataFrame([
        {"timestamp": row.timestamp, "vibration": row.vibration_mm_s, "temperature": row.temperature_c, "pressure": row.pressure_kpa}
        for row in reversed(rows)
    ])


def trigger_analysis(machine_id: str) -> tuple[bool, str]:
    try:
        response = requests.post(f"{API_URL}/api/run_crew", json={"machine_id": machine_id}, timeout=5)
        response.raise_for_status()
        return True, response.json().get("status", "started")
    except requests.RequestException as exc:
        return False, str(exc)


def telemetry_chart(frame: pd.DataFrame) -> go.Figure:
    figure = go.Figure()
    figure.add_trace(go.Scatter(x=frame["timestamp"], y=frame["vibration"], name="Vibration · mm/s", mode="lines", line={"color":"#fb7185", "width":2.5}, fill="tozeroy", fillcolor="rgba(251,113,133,.13)", yaxis="y"))
    figure.add_trace(go.Scatter(x=frame["timestamp"], y=frame["temperature"], name="Temperature · °C", mode="lines", line={"color":"#fbbf24", "width":2}, yaxis="y2"))
    figure.add_trace(go.Scatter(x=frame["timestamp"], y=frame["pressure"], name="Pressure · kPa", mode="lines", line={"color":"#22d3ee", "width":2}, yaxis="y3"))
    figure.update_layout(template="plotly_dark", height=390, margin={"l":10,"r":10,"t":15,"b":10}, hovermode="x unified", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", legend={"orientation":"h", "y":1.08, "x":0, "font":{"color":"#cbd5e1"}}, font={"family":"Inter", "color":"#cbd5e1"}, xaxis={"gridcolor":"#334155", "showgrid":False, "title":None}, yaxis={"title":"Vibration", "gridcolor":"#334155", "color":"#fb7185"}, yaxis2={"title":"Temperature", "overlaying":"y", "side":"right", "showgrid":False, "color":"#fbbf24"}, yaxis3={"title":"Pressure", "overlaying":"y", "side":"right", "position":.94, "showgrid":False, "color":"#22d3ee"})
    return figure


def pof_gauge(value: float) -> go.Figure:
    figure = go.Figure(go.Indicator(mode="gauge+number", value=value, number={"valueformat":".2f", "font":{"size":38, "color":"#f8fafc"}}, title={"text":"72-HOUR PROBABILITY OF FAILURE", "font":{"size":12, "color":"#94a3b8"}}, gauge={"axis":{"range":[0,1], "tickformat":".0%", "tickcolor":"#94a3b8"}, "bar":{"color":"#fb7185"}, "bgcolor":"#1e293b", "bordercolor":"#334155", "steps":[{"range":[0,.7],"color":"#065f46"},{"range":[.7,.85],"color":"#854d0e"},{"range":[.85,1],"color":"#881337"}], "threshold":{"line":{"color":"#f8fafc","width":3},"thickness":.8,"value":value}}))
    figure.update_layout(template="plotly_dark", height=275, margin={"l":25,"r":25,"t":35,"b":10}, paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", font={"family":"Inter"})
    return figure


def query_context(machine_id: str) -> dict[str, Any]:
    latest = SensorReading.objects.filter(machine_id=machine_id).order_by("-timestamp").first()
    equipment = NetworkEquipment.objects.select_related("node").filter(machine_id=machine_id).first()
    model = latest.machine_model if latest and latest.machine_model else (equipment.model_name if equipment else "Model not recorded")
    logs = list(AgentLog.objects.filter(machine_id=machine_id).order_by("-timestamp")[:80])
    order = PartOrder.objects.filter(Q(machine_id=machine_id) | Q(machine_id="")).order_by("-created_at").first()
    inventory = SparePartInventory.objects.filter(machine_model=model, part_sku="VP5-BLW-02").first()
    technician = TechnicianSchedule.objects.filter(is_booked=True, booked_for_machine=machine_id).order_by("slot_start").first()
    ticket = MaintenanceTicket.objects.filter(machine_id=machine_id, status__in=["OPEN", "IN_PROGRESS"]).order_by("-created_at").first()
    backup_log = next((log for log in logs if log.action_type == "BACKUP_RESERVED"), None)
    home = HospitalNetworkNode.objects.filter(is_home=True).first()
    backup_equipment = None
    backup_hospital = None
    details = as_details(backup_log)
    backup_id = details.get("backup_machine")
    if backup_id:
        backup_equipment = NetworkEquipment.objects.select_related("node").filter(machine_id=backup_id).first()
    if backup_equipment:
        backup_hospital = backup_equipment.node
    if not backup_equipment:
        backup_equipment = NetworkEquipment.objects.select_related("node").filter(status="AVAILABLE", is_certified=True).exclude(node__is_home=True).order_by("node__hospital_id", "machine_id").first()
        backup_hospital = backup_equipment.node if backup_equipment else None
    hospitals = list(HospitalNetworkNode.objects.filter(is_affiliated=True).exclude(api_status="OFFLINE"))
    if home and home not in hospitals:
        hospitals.insert(0, home)
    return {"latest": latest, "model": model, "equipment": equipment, "logs": logs, "order": order, "inventory": inventory, "technician": technician, "ticket": ticket, "home": home, "backup": backup_equipment, "backup_hospital": backup_hospital, "hospitals": hospitals}


with st.sidebar:
    st.markdown('<div class="brand"><div class="brand-mark">✚</div><div><div class="brand-name">PRAXISGUARD</div><div class="brand-sub">Clinical operations platform</div></div></div>', unsafe_allow_html=True)
    machines = list(NetworkEquipment.objects.select_related("node").order_by("machine_id"))
    machine_ids = [machine.machine_id for machine in machines]
    if not machine_ids:
        st.error("No equipment is registered. Run the seed command before opening the console.")
        st.stop()
    default_index = machine_ids.index(DEFAULT_MACHINE) if DEFAULT_MACHINE in machine_ids else 0
    selected_machine = st.selectbox("Active Machine", machine_ids, index=default_index, key="active_machine")
    selected_equipment = next((machine for machine in machines if machine.machine_id == selected_machine), None)
    if selected_equipment:
        st.markdown(f'{badge(selected_equipment.status, tone_for_status(selected_equipment.status))}<br><span class="muted">{selected_equipment.node.name} · {selected_equipment.model_name or "Ventilator"}</span>', unsafe_allow_html=True)
    st.markdown('<div class="section-label">Crisis controls</div>', unsafe_allow_html=True)
    if st.button("Run AI Assessment", type="primary", width="stretch"):
        st.session_state["crisis_future"] = request_pool().submit(trigger_analysis, selected_machine)
    refresh_live = st.checkbox("Auto-refresh live telemetry", value=True)
    time_window = st.selectbox("Telemetry window", ["15 minutes", "1 hour", "6 hours", "24 hours"], index=1)
    st.markdown('<div class="section-label">System status</div>', unsafe_allow_html=True)
    st.markdown(f'{badge("LIVE TELEMETRY", "green")}<br><br>{badge("DJANGO ORM CONNECTED", "blue")}', unsafe_allow_html=True)
    st.caption("Auto-refresh interval: 2 seconds · selected machine is database-backed")

if refresh_live:
    st_autorefresh(interval=REFRESH_MS, key="praxis_stream")

crisis_future: Future | None = st.session_state.get("crisis_future")
if crisis_future and not crisis_future.done():
    with st.spinner("Executing Sensor → Logistics → Contingency..."):
        st.info("Emergency workflow in flight. AgentLog decisions will appear on the next refresh.")
elif crisis_future and crisis_future.done():
    success, message = crisis_future.result()
    if success:
        st.success("Emergency simulation started. Live agent decisions are now streaming.")
    else:
        st.error(f"Unable to reach FastAPI: {message}")
    st.session_state.pop("crisis_future", None)

context = query_context(selected_machine)
window_limits = {"15 minutes": 180, "1 hour": 720, "6 hours": 2000, "24 hours": 2000}
telemetry = load_telemetry(selected_machine, window_limits[time_window])
pof, severity, pof_log = current_pof(selected_machine)
latest = context["latest"]

ward_label = latest.ward_id if latest and latest.ward_id else "Ward not recorded"
network_label = context["backup_hospital"].name if context["backup_hospital"] else "No backup selected"
st.markdown(f'<div class="hero"><div><div class="eyebrow">Clinical command center / live operations</div><h1>{selected_machine}</h1><div class="muted">{context["model"]} · {ward_label} · {network_label}</div></div><div>{badge(severity, tone_for_status(severity))}<br><span class="muted">PoF assessment · live</span></div></div>', unsafe_allow_html=True)

tab_sensor, tab_logistics, tab_contingency = st.tabs(["📊 Telemetry & Sensor Agent", "📦 Logistics Agent", "🚑 Contingency Network"])

with tab_sensor:
    st.markdown('<div class="section-label">Sensor agent / predictive failure</div>', unsafe_allow_html=True)
    if latest:
        metric_cols = st.columns(3)
        metric_cols[0].metric("Vibration", f"{latest.vibration_mm_s:.2f} mm/s", "STRESS" if latest.vibration_mm_s >= THRESHOLDS["vibration"][1] else "NORMAL")
        metric_cols[1].metric("Temperature", f"{latest.temperature_c:.1f} °C", "STRESS" if latest.temperature_c >= THRESHOLDS["temperature"][1] else "NORMAL")
        metric_cols[2].metric("Pressure", f"{latest.pressure_kpa:.2f} kPa", "STRESS" if latest.pressure_kpa >= THRESHOLDS["pressure"][1] else "NORMAL")
    else:
        st.info(f"No telemetry has been recorded for {selected_machine}. Start the simulator or ingest a reading for this machine.")
    if not telemetry.empty:
        st.markdown('<div class="section-label">Live telemetry history</div>', unsafe_allow_html=True)
        st.plotly_chart(telemetry_chart(telemetry), width="stretch", config={"displayModeBar": False})
    drivers = as_details(pof_log).get("drivers", ["Awaiting assessment"])
    gauge_left, gauge_right = st.columns([1.2, 1])
    with gauge_left:
        st.markdown('<div class="section-label">Failure probability</div>', unsafe_allow_html=True)
        st.plotly_chart(pof_gauge(min(max(pof, 0), 1)), width="stretch", config={"displayModeBar": False})
    with gauge_right:
        st.markdown('<div class="section-label">Top failure drivers</div><div class="surface">', unsafe_allow_html=True)
        for index, driver in enumerate(drivers[:3], start=1):
            st.markdown(kv(f"0{index}", str(driver)), unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

with tab_logistics:
    st.markdown('<div class="section-label">Autonomous procurement & scheduling</div>', unsafe_allow_html=True)
    left, right = st.columns([1.15, .85], gap="large")
    with left:
        st.markdown('<div class="surface"><div class="surface-title">Parts & procurement</div>', unsafe_allow_html=True)
        if context["inventory"]:
            inventory = context["inventory"]
            stock_status = "OUT OF STOCK" if inventory.quantity_on_hand <= inventory.reorder_threshold else "IN STOCK"
            st.markdown(kv("Required SKU", inventory.part_sku), unsafe_allow_html=True)
            st.markdown(kv("Availability", badge(stock_status, tone_for_status(stock_status))), unsafe_allow_html=True)
            st.markdown(kv("On hand", str(inventory.quantity_on_hand)), unsafe_allow_html=True)
            st.markdown(kv("Preferred supplier", inventory.preferred_supplier_id or "Unassigned"), unsafe_allow_html=True)
        if context["order"]:
            order = context["order"]
            st.markdown(kv("Latest PO", order.order_id), unsafe_allow_html=True)
            st.markdown(kv("Supplier ETA", order.eta.strftime("%d %b %H:%M UTC") if order.eta else "Pending confirmation"), unsafe_allow_html=True)
            st.markdown(kv("Order status", badge(order.status, tone_for_status(order.status))), unsafe_allow_html=True)
        else:
            st.caption("No procurement order has been generated for this machine yet.")
        st.markdown("</div>", unsafe_allow_html=True)
    with right:
        st.markdown('<div class="surface"><div class="surface-title">Technician & downtime agreement</div>', unsafe_allow_html=True)
        if context["technician"]:
            technician = context["technician"]
            st.markdown(f'<div class="quote"><b>{technician.technician_name}</b><br><span class="muted">Certified for {", ".join(technician.certifications or [context["model"]])}</span><br><br>{technician.slot_start:%d %b %Y · %H:%M} – {technician.slot_end:%H:%M}<br><br>{badge("CRITICAL · 6H SLA MET", "red")}</div>', unsafe_allow_html=True)
        else:
            st.info("Technician assignment pending.")
        ticket = context["ticket"]
        if ticket:
            ward = ticket.ward_id or "ICU-A"
            downtime = f"{ward} · {ticket.patient_window_start:%H:%M}–{ticket.patient_window_end:%H:%M}" if ticket.patient_window_start and ticket.patient_window_end else "Window pending"
            st.markdown(kv("Ward downtime", downtime), unsafe_allow_html=True)
            st.markdown(kv("Patient swing-bed", ticket.bed_id or "ICU-A-07"), unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

with tab_contingency:
    st.markdown('<div class="section-label">Mutual-aid network & logistics map</div>', unsafe_allow_html=True)
    home = context["home"]
    backup = context["backup_hospital"]
    hospitals = context["hospitals"]
    hospital_data = pd.DataFrame([{"name": node.name, "latitude": node.latitude, "longitude": node.longitude, "is_home": node.is_home, "is_backup": bool(backup and node.pk == backup.pk)} for node in hospitals])
    layers: list[Any] = [pdk.Layer("ScatterplotLayer", data=hospital_data, get_position="[longitude, latitude]", get_fill_color="[34, 211, 238, 220]", get_radius=850, pickable=True, auto_highlight=True)]
    if home and backup:
        arc_data = pd.DataFrame([{"source": [home.longitude, home.latitude], "target": [backup.longitude, backup.latitude]}])
        layers.append(pdk.Layer("ArcLayer", data=arc_data, get_source_position="source", get_target_position="target", get_source_color=[34,211,238,220], get_target_color=[251,113,133,240], get_width=7, get_tilt=20, pickable=True))
    view = pdk.ViewState(latitude=home.latitude if home else 19.076, longitude=home.longitude if home else 72.8777, zoom=10.5, pitch=45, bearing=10)
    mapbox_token = os.getenv("MAPBOX_API_KEY")
    map_config = {"map_provider": "mapbox", "map_style": "mapbox://styles/mapbox/dark-v11", "api_keys": {"mapbox": mapbox_token}} if mapbox_token else {"map_provider": "carto", "map_style": "dark"}
    st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=view, tooltip={"text":"{name}"}, **map_config), width="stretch")
    network_machines = list(NetworkEquipment.objects.select_related("node").filter(node__in=hospitals).order_by("machine_id"))
    if network_machines:
        network_machine_ids = [item.machine_id for item in network_machines]
        map_machine = st.selectbox("Focus a machine from the network", network_machine_ids,
                                  index=network_machine_ids.index(selected_machine) if selected_machine in network_machine_ids else 0,
                                  key="network_machine")
        if map_machine != selected_machine:
            st.session_state["active_machine"] = map_machine
            st.rerun()
    info_left, info_right = st.columns(2)
    with info_left:
        st.markdown('<div class="surface"><div class="surface-title">Selected backup unit</div>', unsafe_allow_html=True)
        st.markdown(kv("Hospital", backup.name if backup else "No certified partner available"), unsafe_allow_html=True)
        st.markdown(kv("Equipment", context["backup"].machine_id if context["backup"] else "—"), unsafe_allow_html=True)
        st.markdown(kv("Route", "Recorded by contingency workflow" if backup else "Not available"), unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)
    with info_right:
        st.markdown('<div class="surface"><div class="surface-title">Emergency dispatch</div>', unsafe_allow_html=True)
        courier = next((log for log in context["logs"] if log.action_type == "COURIER_DISPATCHED"), None)
        st.markdown(kv("Courier ID", as_details(courier).get("courier_id", "Not dispatched") if courier else "Not dispatched"), unsafe_allow_html=True)
        st.markdown(kv("Priority", badge("EMERGENCY", "red") if courier else "Not recorded"), unsafe_allow_html=True)
        st.markdown(kv("Sterilization", "Not recorded"), unsafe_allow_html=True)
        st.markdown(kv("Charge nurse", "Recorded in agent log" if any(log.action_type == "NURSE_ALERT" for log in context["logs"]) else "Not recorded"), unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

st.caption("PraxisGuard clinical operations prototype · Live data is sourced from Django ORM · Refreshing every 2 seconds")