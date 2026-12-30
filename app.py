import folium
import openmeteo_requests
import pandas as pd
import requests
import requests_cache
from retry_requests import retry
import streamlit as st
from streamlit_folium import st_folium
from physics import (
    MICROCLIMA_CONFIG,
    calcola_friction_fisico,
    simula_serie_temporale
)

SVG_NS = "http://" + "www." + "w3." + "org/2000/svg"
ICON_SVG = (
    f"data:image/svg+xml;utf8,"
    f"<svg xmlns='{SVG_NS}' viewBox='0 0 24 24' fill='none' "
    f"stroke='%2321fff8' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'>"
    f"<polygon points='12 3 22 20 2 20'/>"
    f"<polyline points='8 14 12 10 15 13'/>"
    f"</svg>"
)

st.set_page_config(page_title="Climbing Condies", page_icon=ICON_SVG, layout="wide")

# --- CSS: NASCONDE TOPBAR STREAMLIT, STILE MARGINALE E ACCENTO #21FFF8 ---
st.markdown(
    """
<style>
header[data-testid="stHeader"],
#MainMenu,
footer,
.stDeployButton {
    display: none !important;
    visibility: hidden !important;
}
.block-container {
    padding-top: 1.2rem;
    padding-bottom: 2rem;
}
.app-header {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 0.9rem;
    font-weight: 600;
    color: #6c757d;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    border-bottom: 1px solid rgba(128, 128, 128, 0.2);
    padding-bottom: 0.5rem;
    margin-bottom: 1.2rem;
}
iframe[title="streamlit_folium.st_folium"] {
    filter: grayscale(85%) contrast(92%) brightness(103%);
    border-radius: 8px;
}
.score-card {
    background: rgba(33, 255, 248, 0.08);
    border: 1.5px solid #21fff8;
    border-radius: 10px;
    padding: 1rem 1.2rem;
    text-align: center;
}
.score-label {
    font-size: 0.78rem;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    opacity: 0.8;
    margin-bottom: 0.2rem;
}
.score-value {
    font-size: 2.6rem;
    font-weight: 800;
    color: #21fff8;
    text-shadow: 0 0 12px rgba(33, 255, 248, 0.35);
    line-height: 1.1;
}
.best-window-banner {
    background: rgba(33, 255, 248, 0.10);
    border-left: 5px solid #21fff8;
    border-top: 1px solid rgba(33, 255, 248, 0.35);
    border-right: 1px solid rgba(33, 255, 248, 0.35);
    border-bottom: 1px solid rgba(33, 255, 248, 0.35);
    border-radius: 8px;
    padding: 0.9rem 1.1rem;
    margin-bottom: 1rem;
}
.best-window-title {
    font-size: 0.8rem;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: #21fff8;
    font-weight: 700;
}
.best-window-main {
    font-size: 1.15rem;
    font-weight: 700;
    margin-top: 0.2rem;
}
</style>
<div class="app-header">
<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#21fff8" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 3 22 20 2 20"></polygon><polyline points="8 14 12 10 15 13"></polyline></svg>
<span>Climbing Condies &nbsp;·&nbsp; Outdoor Friction &amp; Microclimate Lab</span>
</div>
""",
    unsafe_allow_html=True
)


# --- CLIENT UFFICIALE OPEN-METEO ---
@st.cache_resource
def get_openmeteo_client():
    cache_session = requests_cache.CachedSession(".cache", expire_after=900)
    retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
    return openmeteo_requests.Client(session=retry_session)

@st.cache_data(ttl=3600)
def cerca_localita(nome: str):
    endpoint = "".join(["https://", "geocoding-api.", "open-meteo", ".com/v1/search"])
    params = {"name": nome, "count": 5, "language": "it", "format": "json"}
    resp = requests.get(endpoint, params=params, timeout=10)
    resp.raise_for_status()
    return resp.json().get("results", [])

def ottieni_meteo_14_giorni(lat: float, lon: float):
    client = get_openmeteo_client()
    url = "".join(["https://", "api.", "open-meteo", ".com/v1/forecast"])
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": [
            "temperature_2m",
            "relative_humidity_2m",
            "dew_point_2m",
            "wind_speed_10m",
            "direct_radiation",
            "is_day"
        ],
        "hourly": [
            "temperature_2m",
            "relative_humidity_2m",
            "wind_speed_10m",
            "direct_radiation",
            "precipitation"
        ],
        "past_days": 7,
        "forecast_days": 7,
        "timezone": "auto"
    }
    responses = client.weather_api(url, params=params)
    response = responses[0]

    curr_obj = response.Current()
    utc_offset = response.UtcOffsetSeconds()
    now_dt = pd.to_datetime(curr_obj.Time() + utc_offset, unit="s")

    current = {
        "time": now_dt,
        "temperature_2m": round(float(curr_obj.Variables(0).Value()), 1),
        "relative_humidity_2m": int(round(curr_obj.Variables(1).Value())),
        "dew_point_2m": round(float(curr_obj.Variables(2).Value()), 1),
        "wind_speed_10m": round(float(curr_obj.Variables(3).Value()), 1),
        "direct_radiation": round(float(curr_obj.Variables(4).Value()), 0),
        "is_day": int(curr_obj.Variables(5).Value())
    }

    hourly = response.Hourly()
    date_range = pd.date_range(
        start=pd.to_datetime(hourly.Time() + utc_offset, unit="s"),
        end=pd.to_datetime(hourly.TimeEnd() + utc_offset, unit="s"),
        freq=pd.Timedelta(seconds=hourly.Interval()),
        inclusive="left"
    )

    df_hourly = pd.DataFrame({
        "time": date_range,
        "temperature_2m": hourly.Variables(0).ValuesAsNumpy(),
        "relative_humidity_2m": hourly.Variables(1).ValuesAsNumpy(),
        "wind_speed_10m": hourly.Variables(2).ValuesAsNumpy(),
        "direct_radiation": hourly.Variables(3).ValuesAsNumpy(),
        "precipitation": hourly.Variables(4).ValuesAsNumpy()
    })

    df_past_24 = df_hourly[(df_hourly["time"] <= now_dt) & (df_hourly["time"] >= now_dt - pd.Timedelta(hours=24))]
    past_temps = df_past_24["temperature_2m"].dropna().tolist()
    pioggia_24h = round(float(df_past_24["precipitation"].fillna(0).sum()), 1)

    return current, df_hourly, now_dt, past_temps, pioggia_24h

# --- STATO SESSIONE ---
if "pin_lat" not in st.session_state:
    st.session_state.pin_lat = 46.2389
if "pin_lon" not in st.session_state:
    st.session_state.pin_lon = 9.6361
if "map_zoom" not in st.session_state:
    st.session_state.map_zoom = 12
if "nome_posto" not in st.session_state:
    st.session_state.nome_posto = "Val Masino (Punto selezionato)"
if "meteo_14d" not in st.session_state:
    st.session_state.meteo_14d = None

# ==========================================================
# SEZIONE 1: LOCALITÀ
# ==========================================================
with st.container(border=True):
    st.subheader("1. Località")
    col_search, col_map = st.columns([1, 2])

    with col_search:
        query = st.text_input("Cerca zona o comune", placeholder="Es. Val di Zoldo, Arco, Fontainebleau...")
        if query:
            try:
                risultati = cerca_localita(query)
                if risultati:
                    opzioni = {
                        f"{r['name']} ({r.get('admin1', '')}, {r.get('country', '')})": r
                        for r in risultati
                    }
                    scelta = st.selectbox("Vai a", list(opzioni.keys()))
                    if st.button("Centra mappa qui", use_container_width=True):
                        r_sel = opzioni[scelta]
                        st.session_state.pin_lat = r_sel["latitude"]
                        st.session_state.pin_lon = r_sel["longitude"]
                        st.session_state.map_zoom = 13
                        st.session_state.nome_posto = scelta
                        st.rerun()
                else:
                    st.caption("Nessun risultato trovato.")
            except Exception as e:
                st.error(f"Errore ricerca: {e}")

        st.caption(f"Punto attivo: **{st.session_state.nome_posto}**")

        if st.button("Analizza questo punto", type="primary", use_container_width=True):
            with st.spinner("Scaricamento dati meteo e storico 7gg..."):
                try:
                    curr, df_h, now_dt, past_t, rain_24 = ottieni_meteo_14_giorni(
                        st.session_state.pin_lat, st.session_state.pin_lon
                    )
                    st.session_state.meteo_14d = {
                        "current": curr,
                        "df_hourly": df_h,
                        "now_dt": now_dt,
                        "past_temps": past_t,
                        "pioggia_24h": rain_24,
                        "fonte": st.session_state.nome_posto
                    }
                except Exception as e:
                    st.error(f"Errore connessione Open-Meteo: {e}")

    with col_map:
        m = folium.Map(
            location=[st.session_state.pin_lat, st.session_state.pin_lon],
            zoom_start=st.session_state.map_zoom,
            tiles="OpenStreetMap",
            control_scale=False
        )
        folium.CircleMarker(
            location=[st.session_state.pin_lat, st.session_state.pin_lon],
            radius=8,
            color="#21fff8",
            fill=True,
            fill_color="#21fff8",
            fill_opacity=0.95,
            tooltip="Linea selezionata"
        ).add_to(m)

        map_data = st_folium(m, height=270, use_container_width=True, key="mappa_settore")
        if map_data and map_data.get("last_clicked"):
            clicked_lat = map_data["last_clicked"]["lat"]
            clicked_lon = map_data["last_clicked"]["lng"]
            if abs(clicked_lat - st.session_state.pin_lat) > 0.0001 or abs(clicked_lon - st.session_state.pin_lon) > 0.0001:
                st.session_state.pin_lat = clicked_lat
                st.session_state.pin_lon = clicked_lon
                st.session_state.nome_posto = "Punto selezionato su mappa"
                st.rerun()

# ==========================================================
# SEZIONI 2 & 3: LA LINEA D'ARRAMPICATA E IL CLIMBER
# ==========================================================
col_linea, col_climber = st.columns(2)

with col_linea:
    with st.container(border=True):
        st.subheader("2. La Linea d'Arrampicata")
        roccia = st.selectbox(
            "Tipo di roccia",
            ["Granito / Gneiss", "Arenaria", "Calcare", "Porfido / Basalto"]
        )
        contesto_linea = st.selectbox(
            "Posizione e microclima della linea",
            list(MICROCLIMA_CONFIG.keys())
        )
        c_exp, c_prese = st.columns(2)
        sole = c_exp.radio(
            "Esposizione al sole",
            ["Ombra / Bosco", "Sole diretto"]
        )
        prese = c_prese.radio(
            "Prese prevalenti",
            ["Miste / Tacche", "Svasi / Compressione"]
        )

with col_climber:
    with st.container(border=True):
        st.subheader("3. Il Climber")
        SUDORAZIONE_MAP = {
            "1 · Molto secche": 1,
            "2 · Secche": 2,
            "3 · Nella media": 3,
            "4 · Sudate": 4,
            "5 · Molto sudate": 5
        }
        sudorazione_label = st.select_slider(
            "Sudorazione delle mani",
            options=list(SUDORAZIONE_MAP.keys()),
            value="3 · Nella media"
        )
        sudorazione = SUDORAZIONE_MAP[sudorazione_label]
        st.caption(
            "1–2: pelle vitrea/secca (preferisce aria leggermente più umida o mite)\n\n"
            "4–5: sudorazione elevata (richiede aria secca, fresco e ventilazione)."
        )

# ==========================================================
# SEZIONE 4: RISULTATI DEL MODELLO
# ==========================================================
dati_caricati = st.session_state.meteo_14d

st.markdown("### Risultato Condizioni")
with st.container(border=True):
    if dati_caricati:
        curr = dati_caricati["current"]
        temp = float(curr["temperature_2m"])
        ur = int(curr["relative_humidity_2m"])
        vento = int(round(curr["wind_speed_10m"]))
        rad = int(round(curr.get("direct_radiation", 0)))
        rain_24 = dati_caricati["pioggia_24h"]
        past_t = dati_caricati["past_temps"]
        st.caption(
            f"Dati reali: **{dati_caricati['fonte']}** · "
            f"Rilevamento: {dati_caricati['now_dt'].strftime('%d/%m/%Y %H:%M')} · "
            f"Pioggia ultime 24h: {rain_24} mm"
        )
    else:
        temp, ur, vento, rad, rain_24 = 9.0, 55, 12, 350, 0.0
        past_t = [6.0, 5.0, 4.5, 5.5, 7.0, 8.5, 9.0]
        st.caption("Anteprima simulata (seleziona una località e clicca **Analizza questo punto** per i dati reali).")

    score, vpd, dp, t_roccia, spread_r, vento_eff, note = calcola_friction_fisico(
        temp, ur, vento, rad, past_t, rain_24, sole, roccia, sudorazione, contesto_linea
    )

    if prese == "Svasi / Compressione" and score < 85:
        score = max(0, score - 5)
        note.append("Prese svase / compressione: tolleranza ridotta a umidità e calore.")

    c_score, c_metrics = st.columns([1, 2.5])

    with c_score:
        st.markdown(
            f"""
            <div class="score-card">
                <div class="score-label">Friction Score</div>
                <div class="score-value">{score} <span style="font-size:1.1rem; opacity:0.7;">/ 100</span></div>
            </div>
            """,
            unsafe_allow_html=True
        )
        st.write("")
        if score >= 80:
            st.success("🔥 **Send Temps!**")
        elif score >= 60:
            st.info("👍 **Buone condizioni**")
        elif score >= 40:
            st.warning("⚠️ **Condizioni mediocri**")
        else:
            st.error("💧 **Condizioni critiche**")

    with c_metrics:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("T° Roccia", f"{t_roccia} °C", delta=f"{round(t_roccia - temp, 1)}° vs aria", delta_color="off")
        m2.metric("T° Aria", f"{temp} °C")
        m3.metric("VPD", f"{vpd} kPa")
        m4.metric("Vento Linea", f"{vento_eff} km/h")

        if note:
            for n in note:
                st.write(f"• {n}")

    # --- DETTAGLIO STORICO 7GG E FORECAST 7GG ---
    if dati_caricati:
        st.divider()
        with st.expander("Dettaglio: Forecast & Storico", expanded=True):
            df_sim = simula_serie_temporale(
                dati_caricati["df_hourly"], sole, roccia, sudorazione, contesto_linea
            )
            now_dt = dati_caricati["now_dt"]
            df_storico = df_sim[df_sim["time"] <= now_dt].copy()
            df_futuro = df_sim[df_sim["time"] >= now_dt].copy()

            tab_future, tab_past = st.tabs(["⏩ Forecast", "⏪ Storico"])

            with tab_future:
                solo_diurne = st.checkbox("Filtra solo fascia diurna (08:00 - 19:00)", value=True, key="chk_diurne")
                df_f_view = df_futuro.copy()
                if solo_diurne:
                    df_f_view = df_f_view[(df_f_view["time"].dt.hour >= 8) & (df_f_view["time"].dt.hour <= 19)]

                if not df_f_view.empty:
                    migliore = df_f_view.loc[df_f_view["Friction_Score"].idxmax()]
                    st.markdown(
                        f"""
                        <div class="best-window-banner">
                            <div class="best-window-title">🏆 Finestra Migliore Prevista</div>
                            <div class="best-window-main">
                                {migliore['time'].strftime('%A %d/%m · ore %H:%M')} &nbsp;—&nbsp;
                                <span style="color:#21fff8;">Score {int(migliore['Friction_Score'])}/100</span>
                            </div>
                            <div style="font-size:0.88rem; opacity:0.85; margin-top:0.2rem;">
                                T° Roccia stimata: <b>{migliore['T_roccia']}°C</b> &nbsp;|&nbsp;
                                VPD: <b>{migliore['VPD']} kPa</b> &nbsp;|&nbsp;
                                T° Aria: <b>{round(float(migliore['T_aria']), 1)}°C</b>
                            </div>
                        </div>
                        """,
                        unsafe_allow_html=True
                    )

                df_f_idx = df_f_view.set_index("time")
                st.markdown("**Andamento Friction Score previsto (0–100)**")
                st.area_chart(df_f_idx[["Friction_Score"]], color="#21fff8", height=220)

                g1, g2 = st.columns(2)
                with g1:
                    st.markdown("**T° Aria vs T° Roccia Stimata (°C)**")
                    st.line_chart(df_f_idx[["T_aria", "T_roccia"]], height=200)
                with g2:
                    st.markdown("**Pioggia (mm) & VPD (kPa)**")
                    st.bar_chart(df_f_idx[["Pioggia_mm"]], height=100)
                    st.line_chart(df_f_idx[["VPD"]], height=100)

            with tab_past:
                st.caption("Evoluzione delle condizioni negli ultimi 7 giorni sulla linea configurata.")
                df_p_idx = df_storico.set_index("time")
                st.markdown("**Andamento Friction Score storico (0–100)**")
                st.area_chart(df_p_idx[["Friction_Score"]], color="#21fff8", height=220)

                g1, g2 = st.columns(2)
                with g1:
                    st.markdown("**T° Aria vs T° Roccia Stimata (°C)**")
                    st.line_chart(df_p_idx[["T_aria", "T_roccia"]], height=200)
                with g2:
                    st.markdown("**Pioggia (mm) & VPD (kPa)**")
                    st.bar_chart(df_p_idx[["Pioggia_mm"]], height=100)
                    st.line_chart(df_p_idx[["VPD"]], height=100)
