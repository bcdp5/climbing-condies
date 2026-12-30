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

st.set_page_config(page_title="Climbing Condies", page_icon="🧗", layout="wide")

# --- CSS PER TITOLO MARGINALE E MAPPA MINIMALE DESATURATA ---
st.markdown(
    """
    <style>
        .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
        .app-header {
            font-size: 0.95rem;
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
    </style>
    <div class="app-header">🧗 Climbing Condies &nbsp;·&nbsp; Outdoor Friction &amp; Microclimate Lab</div>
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
    # Dentro cerca_localita(nome: str):
    endpoint = "".join(["https://", "geocoding-api.", "open-meteo", ".com/v1/search"])
    params = {"name": nome, "count": 5, "language": "it", "format": "json"}
    resp = requests.get(endpoint, params=params, timeout=10)
    resp.raise_for_status()
    return resp.json().get("results", [])

def ottieni_meteo_14_giorni(lat: float, lon: float):
    client = get_openmeteo_client()
    # Dentro ottieni_meteo_14_giorni(lat: float, lon: float):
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

    # 1. Estrazione dati Current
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

    # 2. Estrazione dati Hourly (7gg passati + 7gg futuri)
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

    # Storico ultime 24 ore per inerzia termica e pioggia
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
# SEZIONE 1: CONFIGURAZIONE LOCALITÀ (RICERCA + MAPPA MINIMALE)
# ==========================================================
with st.container(border=True):
    st.subheader("1. Località del Settore")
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

        st.info("Clicca direttamente sulla mappa per spostare il segnaposto sul masso o sul versante esatto.")
        st.caption(f"Punto attivo: **{st.session_state.nome_posto}**")

        if st.button("📡 Analizza questo punto", type="primary", use_container_width=True):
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
            color="#c0392b",
            fill=True,
            fill_color="#c0392b",
            fill_opacity=0.95,
            tooltip="Settore selezionato"
        ).add_to(m)

        map_data = st_folium(m, height=280, use_container_width=True, key="mappa_settore")
        if map_data and map_data.get("last_clicked"):
            clicked_lat = map_data["last_clicked"]["lat"]
            clicked_lon = map_data["last_clicked"]["lng"]
            if abs(clicked_lat - st.session_state.pin_lat) > 0.0001 or abs(clicked_lon - st.session_state.pin_lon) > 0.0001:
                st.session_state.pin_lat = clicked_lat
                st.session_state.pin_lon = clicked_lon
                st.session_state.nome_posto = "Punto selezionato su mappa"
                st.rerun()



# ==========================================================
# SEZIONI 2 & 3: IL SASSO E IL CLIMBER
# ==========================================================
col_sasso, col_climber = st.columns(2)

with col_sasso:
    with st.container(border=True):
        st.subheader("2. Il Sasso")
        roccia = st.selectbox(
            "Tipo di roccia",
            ["Granito / Gneiss", "Arenaria", "Calcare", "Porfido / Basalto"]
        )
        contesto_masso = st.selectbox(
            "Posizione e microclima del masso",
            list(MICROCLIMA_CONFIG.keys())
        )
        sole = st.radio(
            "Esposizione al sole",
            ["Ombra / Bosco", "Sole diretto"],
            horizontal=True
        )

with col_climber:
    with st.container(border=True):
        st.subheader("3. Il Climber")
        sudorazione = st.slider(
            "Livello di sudorazione delle mani (1 = molto secche, 5 = molto sudate)",
            1, 5, 3
        )
        st.caption(
            "1–2: Pelle secca/vitrea (predilige un po' di umidità o temperatura mite) · "
            "4–5: Sudorazione intensa (richiede freddo secco e vento)."
        )
        prese = st.radio(
            "Prese prevalenti sul progetto",
            ["Miste / Tacche", "Svasi / Compressione"],
            horizontal=True
        )

# ==========================================================
# SEZIONE 4: RISULTATI DEL MODELLO (IN EVIDENZA)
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
        st.caption("Anteprima simulata (seleziona un punto sulla mappa e clicca **Analizza questo punto** per i dati reali).")

    score, vpd, dp, t_roccia, spread_r, vento_eff, note = calcola_friction_fisico(
        temp, ur, vento, rad, past_t, rain_24, sole, roccia, sudorazione, contesto_masso
    )

    # Piccolo aggiustamento se il progetto è su svasi puri (più sensibili all'attrito)
    if prese == "Svasi / Compressione" and score < 85:
        score = max(0, score - 5)
        note.append("Prese svase / compressione: tolleranza ridotta a umidità e calore.")

    # Riquadro principale Score + Metriche fisiche
    c_score, c_metrics = st.columns([1, 2.5])

    with c_score:
        st.metric(label="FRICTION SCORE", value=f"{score} / 100")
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
        m4.metric("Vento Masso", f"{vento_eff} km/h")

        if note:
            for n in note:
                st.write(f"• {n}")

    # --- DETTAGLIO STORICO 7GG E FORECAST 7GG ---
    if dati_caricati:
        st.divider()
        with st.expander("📊 Vai al dettaglio: Storico 7 giorni & Forecast 7 giorni", expanded=True):
            df_sim = simula_serie_temporale(
                dati_caricati["df_hourly"], sole, roccia, sudorazione, contesto_masso
            )
            now_dt = dati_caricati["now_dt"]
            df_storico = df_sim[df_sim["time"] <= now_dt].copy()
            df_futuro = df_sim[df_sim["time"] >= now_dt].copy()

            tab_future, tab_past = st.tabs(["⏩ Forecast Prossimi 7 Giorni", "⏪ Storico Ultimi 7 Giorni"])

            with tab_future:
                solo_diurne = st.checkbox("Filtra solo fascia diurna (08:00 - 19:00)", value=True, key="chk_diurne")
                df_f_view = df_futuro.copy()
                if solo_diurne:
                    df_f_view = df_f_view[(df_f_view["time"].dt.hour >= 8) & (df_f_view["time"].dt.hour <= 19)]

                if not df_f_view.empty:
                    migliore = df_f_view.loc[df_f_view["Friction_Score"].idxmax()]
                    st.success(
                        f"🏆 **Finestra migliore prevista:** {migliore['time'].strftime('%A %d/%m ore %H:%M')} — "
                        f"**Score {int(migliore['Friction_Score'])}/100** (T° Roccia: {migliore['T_roccia']}°C, VPD: {migliore['VPD']} kPa)"
                    )

                df_f_idx = df_f_view.set_index("time")
                st.markdown("**Andamento Friction Score previsto (0–100)**")
                st.area_chart(df_f_idx[["Friction_Score"]], color="#1565c0", height=220)

                g1, g2 = st.columns(2)
                with g1:
                    st.markdown("**T° Aria vs T° Roccia Stimata (°C)**")
                    st.line_chart(df_f_idx[["T_aria", "T_roccia"]], height=200)
                with g2:
                    st.markdown("**Pioggia (mm) & VPD (kPa)**")
                    st.bar_chart(df_f_idx[["Pioggia_mm"]], height=100)
                    st.line_chart(df_f_idx[["VPD"]], height=100)

            with tab_past:
                st.caption("Evoluzione delle condizioni negli ultimi 7 giorni sul masso configurato.")
                df_p_idx = df_storico.set_index("time")
                st.markdown("**Andamento Friction Score storico (0–100)**")
                st.area_chart(df_p_idx[["Friction_Score"]], color="#2e7d32", height=220)

                g1, g2 = st.columns(2)
                with g1:
                    st.markdown("**T° Aria vs T° Roccia Stimata (°C)**")
                    st.line_chart(df_p_idx[["T_aria", "T_roccia"]], height=200)
                with g2:
                    st.markdown("**Pioggia (mm) & VPD (kPa)**")
                    st.bar_chart(df_p_idx[["Pioggia_mm"]], height=100)
                    st.line_chart(df_p_idx[["VPD"]], height=100)
