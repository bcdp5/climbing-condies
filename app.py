import os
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

st.set_page_config(
    page_title="Climbing Condies",
    page_icon=ICON_SVG,
    layout="wide",
    initial_sidebar_state="collapsed"
)

FAQ_EN_MARKDOWN = """
# Climbing Condies · FAQ & Physical Model

**Climbing Condies** estimates skin-to-rock friction quality for outdoor climbing and bouldering.

Instead of relying solely on air temperature, the algorithm estimates **rock surface temperature**, **Vapor Pressure Deficit (VPD)**, and **line microclimate** by combining live weather data, the past 7 days of history, and a 7-day forecast via Open-Meteo.

---

## How the Friction Score (0 – 100) is Calculated

The model starts from an ideal baseline of **100 points** and applies penalties or bonuses based on five physical phenomena governing skin, climbing shoe rubber, and rock interaction.

### 1. Thermal Inertia & Rock Temperature ($T_{\\text{rock}}$)
Rock responds slowly to air temperature swings and absorbs direct solar radiation.
* **Thermal Inertia (24h):** an exponentially weighted moving average of the last 24 hours of air temperatures (giving higher weight to recent hours), adjusted by ground-contact or canopy thermal offsets.
* **Solar Radiation:** if the climbing line is exposed to *Direct sun*, solar irradiance ($W/m^2$) raises $T_{\\text{rock}}$ based on rock albedo (e.g. dark *Porphyry/Basalt* heats up faster than light *Limestone*) and tree-canopy filtering.
* **Rubber Rheology:** below $1^\\circ\\text{C}$ shoe rubber stiffens and loses mechanical grip; above the optimal threshold ($T_{\\text{ideal}}$, scaling from $9.5^\\circ\\text{C}$ down to $5.1^\\circ\\text{C}$ as climber sweat increases) rubber softens and contact sweating rises.

### 2. Vapor Pressure Deficit (VPD)
**VPD** (in $\\text{kPa}$) measures the drying power of air and how fast sweat evaporates from fingertips:
$$\\text{VPD} = e_s(T_{\\text{air}}) - e_a$$
where $e_s$ is saturation vapor pressure (Tetens equation) and $e_a = e_s \\cdot \\frac{\\text{RH}}{100}$ is actual vapor pressure.
* Optimal VPD scales dynamically with climber sweat level (from $\\approx 0.40\\text{ kPa}$ for very dry skin to $\\approx 0.84\\text{ kPa}$ for sweaty hands).
* Values $< 0.25\\text{ kPa}$ indicate near-saturated air (sweat cannot evaporate); values $> 1.40\\text{ kPa}$ can cause glassy, low-friction skin for dry-skinned climbers.

### 3. Condensation Risk & Dew Point ($DP$)
Dew point is computed via the *Magnus-Tetens* approximation and compared directly against **estimated rock temperature** ($\\Delta T = T_{\\text{rock}} - DP$):
* **$\\Delta T < 1.5^\\circ\\text{C}$:** condensation alert ($-35$ pts), invisible moisture film forming on cold rock.
* **$1.5^\\circ\\text{C} \\le \\Delta T < 3.5^\\circ\\text{C}$:** narrow spread ($-15$ pts), reduced friction on slopers.

### 4. Line Microclimate & Effective Airflow
The immediate environment around the climbing line modulates wind, sun, and ground moisture:
* **Exposed / Above ground:** receives $100\\%$ of measured wind, fastest drying and evaporation.
* **Sheltered by trees or overhangs:** wind attenuated to $65\\%$, sun filtered to $45\\%$, slight ground cooling ($-1.0^\\circ\\text{C}$).
* **Low / Partially embedded in dense forest:** wind reduced to $35\\%$, ground contact cooling ($-2.2^\\circ\\text{C}$), and extra penalty for capillary moisture rise.

An effective breeze on the line between **8 and 25 km/h** grants a friction bonus via convective sweat evaporation.

### 5. 24h Rain History & Rock Type
Cumulative rainfall over the previous 24 hours is weighted by microclimate and rock porosity, with a strict penalty on **Sandstone** (where absorbed pore water weakens mineral bonds and increases hold breakage risk).
"""

TEXTS = {
    "it": {
        "nav_app": "Friction Lab",
        "nav_faq": "FAQ",
        "nav_contact": "Contatti",
        "menu_title": "Navigazione",
        "sec1_title": "1. Località",
        "search_label": "Cerca zona o comune",
        "search_ph": "Es. Val di Zoldo, Arco, Fontainebleau...",
        "select_loc": "Vai a",
        "center_btn": "Centra mappa qui",
        "no_results": "Nessun risultato trovato.",
        "active_point": "Punto attivo",
        "analyze_btn": "Analizza",
        "spinner_msg": "Scaricamento dati meteo e storico 7gg...",
        "sec2_title": "2. La Linea d'Arrampicata",
        "rock_label": "Tipo di roccia",
        "rocks": {
            "granite": "Granito / Gneiss",
            "sandstone": "Arenaria",
            "limestone": "Calcare",
            "porphyry": "Porfido / Basalto"
        },
        "micro_label": "Posizione e microclima della linea",
        "sun_label": "Esposizione al sole",
        "sun_opts": {"shade": "Ombra / Bosco", "sun": "Sole diretto"},
        "holds_label": "Prese prevalenti",
        "holds_opts": {"edges": "Miste / Tacche", "slopers": "Svasi / Compressione"},
        "sec3_title": "3. Il Climber",
        "sweat_label": "Sudorazione delle mani",
        "sweat_levels": {
            "1 · Molto secche": 1,
            "2 · Secche": 2,
            "3 · Nella media": 3,
            "4 · Sudate": 4,
            "5 · Molto sudate": 5
        },
        "sweat_caption": "1–2: pelle vitrea/secca (preferisce aria leggermente più umida o mite)  \n4–5: sudorazione elevata (richiede aria secca, fresco e ventilazione).",
        "res_title": "Risultato Condizioni",
        "real_data": "Dati reali",
        "recorded_at": "Rilevamento",
        "rain_24h": "Pioggia ultime 24h",
        "sim_caption": "Anteprima simulata (seleziona una località e clicca **Analizza** per i dati reali).",
        "sloper_note": "Prese svase / compressione: tolleranza ridotta a umidità e calore.",
        "verdict_send": "**Send Temps!**",
        "verdict_good": "**Buone condizioni**",
        "verdict_fair": "**Condizioni mediocri**",
        "verdict_poor": "**Condizioni critiche**",
        "m_rock": "T° Roccia",
        "m_air": "T° Aria",
        "m_wind": "Vento Linea",
        "vs_air": "vs aria",
        "expander_title": "Dettaglio",
        "tab_future": "Forecast",
        "tab_past": "Storico",
        "daytime_only": "Filtra solo fascia diurna (08:00 - 19:00)",
        "best_win_title": "Finestra Migliore Prevista",
        "at_hour": "ore",
        "est_rock": "T° Roccia stimata",
        "chart_score_f": "**Andamento Friction Score previsto (0–100)**",
        "chart_score_p": "**Andamento Friction Score storico (0–100)**",
        "chart_temp": "**T° Aria vs T° Roccia Stimata (°C)**",
        "chart_rain_vpd": "**Pioggia (mm) & VPD (kPa)**",
        "past_caption": "Evoluzione delle condizioni negli ultimi 7 giorni sulla linea configurata.",
        "days": ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"],
        "contact_title": "Contatti & Feedback",
        "contact_sub": "Hai suggerimenti sul modello fisico, bug da segnalare o idee per nuove funzioni? Compila il modulo dedicato qui sotto (non richiede la tua email personale):",
        "gform_btn": "Apri il Modulo Google di Feedback"
    },


      "en": {
        "nav_app": "Friction Lab",
        "nav_faq": "FAQ",
        "nav_contact": "Contact",
        "menu_title": "Navigation",
        "sec1_title": "1. Location",
        "search_label": "Search area or town",
        "search_ph": "e.g. Val di Zoldo, Arco, Fontainebleau...",
        "select_loc": "Go to",
        "center_btn": "Center map here",
        "no_results": "No results found.",
        "active_point": "Active point",
        "analyze_btn": "Analyze",
        "spinner_msg": "Fetching weather data & 7-day history...",
        "sec2_title": "2. The Climbing Line",
        "rock_label": "Rock type",
        "rocks": {
            "granite": "Granite / Gneiss",
            "sandstone": "Sandstone",
            "limestone": "Limestone",
            "porphyry": "Porphyry / Basalt"
        },
        "micro_label": "Line position & microclimate",
        "sun_label": "Sun exposure",
        "sun_opts": {"shade": "Shade / Forest", "sun": "Direct sun"},
        "holds_label": "Dominant holds",
        "holds_opts": {"edges": "Mixed / Edges", "slopers": "Slopers / Compression"},
        "sec3_title": "3. The Climber",
        "sweat_label": "Hand sweat level",
        "sweat_levels": {
            "1 · Very dry": 1,
            "2 · Dry": 2,
            "3 · Average": 3,
            "4 · Sweaty": 4,
            "5 · Very sweaty": 5
        },
        "sweat_caption": "1–2: glassy/dry skin (prefers slightly higher humidity or milder temps)  \n4–5: heavy sweating (requires dry air, cool temps, and airflow).",
        "res_title": "Conditions Result",
        "real_data": "Live data",
        "recorded_at": "Timestamp",
        "rain_24h": "Rain last 24h",
        "sim_caption": "Simulated preview (select a location and click **Analyze** for live data).",
        "sloper_note": "Slopers / compression holds: reduced tolerance to humidity and warmth.",
        "verdict_send": "**Send Temps!**",
        "verdict_good": "**Good conditions**",
        "verdict_fair": "**Fair conditions**",
        "verdict_poor": "**Poor conditions**",
        "m_rock": "Rock Temp",
        "m_air": "Air Temp",
        "m_wind": "Line Wind",
        "vs_air": "vs air",
        "expander_title": "Details",
        "tab_future": "Forecast",
        "tab_past": "History",
        "daytime_only": "Daytime hours only (08:00 - 19:00)",
        "best_win_title": "Best Forecasted Window",
        "at_hour": "at",
        "est_rock": "Est. Rock Temp",
        "chart_score_f": "**Forecasted Friction Score Trend (0–100)**",
        "chart_score_p": "**Historical Friction Score Trend (0–100)**",
        "chart_temp": "**Air Temp vs Estimated Rock Temp (°C)**",
        "chart_rain_vpd": "**Precipitation (mm) & VPD (kPa)**",
        "past_caption": "Evolution of conditions over the past 7 days on the configured line.",
        "days": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        "contact_title": "Contact & Feedback",
        "contact_sub": "Have suggestions on the physical model, bugs to report, or ideas for new features? Fill out the dedicated form below (no personal email required):",
        "gform_btn": "Open Google Feedback Form"
    }
}

st.html(
    """
<link href="https://googleapis.com" rel="stylesheet" />
<style>
:root {
    --primary-color: rgb(0, 65, 229) !important;
}
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stMain"] {
    background-color: #222429 !important;
    color: #f0f2f6 !important;
}
section[data-testid="stSidebar"] {
    background-color: #1b1d21 !important;
}
#MainMenu,
footer,
.stDeployButton,
[data-testid="stAppDeployButton"],
[data-testid="stMainMenu"] {
    display: none !important;
    visibility: hidden !important;
}
header[data-testid="stHeader"] {
    background: transparent !important;
    border-bottom: none !important;
}
[data-testid="stSidebarCollapsedControl"],
button[data-testid="stBaseButton-headerNoPadding"] {
    display: flex !important;
    visibility: visible !important;
    opacity: 1 !important;
    color: #f0f2f6 !important;
    background-color: rgba(255, 255, 255, 0.06) !important;
    border: 1px solid rgba(255, 255, 255, 0.14) !important;
    border-radius: 8px !important;
    z-index: 999999 !important;
}
.block-container {
    padding-top: 1.2rem;
    padding-bottom: 2rem;
}
button[kind="primary"],
a[kind="primary"],
button[data-testid="stBaseButton-primary"],
a[data-testid="stBaseButton-primary"] {
    background-color: rgb(0, 65, 229) !important;
    border-color: rgb(0, 65, 229) !important;
    color: #ffffff !important;
}
button[kind="primary"]:hover,
a[kind="primary"]:hover,
button[data-testid="stBaseButton-primary"]:hover {
    background-color: rgb(0, 50, 185) !important;
    border-color: rgb(0, 50, 185) !important;
}
div[data-baseweb="slider"] div[role="slider"] {
    background-color: rgb(0, 65, 229) !important;
    border-color: rgb(0, 65, 229) !important;
}
div[data-baseweb="slider"] > div > div > div:first-child {
    background-color: rgb(0, 65, 229) !important;
}
input[type="radio"]:checked + div,
div[role="radiogroup"] label[data-checked="true"] > div:first-child,
div[data-baseweb="checkbox"] span[aria-checked="true"] {
    background-color: rgb(0, 65, 229) !important;
    border-color: rgb(0, 65, 229) !important;
}
button[data-baseweb="tab"][aria-selected="true"] {
    color: #21fff8 !important;
}
div[data-baseweb="tab-highlight"] {
    background-color: rgb(0, 65, 229) !important;
}
section[data-testid="stSidebar"] button {
    border: none !important;
    box-shadow: none !important;
    justify-content: flex-start !important;
    text-align: left !important;
    border-radius: 8px !important;
    padding: 0.55rem 0.85rem !important;
}
section[data-testid="stSidebar"] button > div,
section[data-testid="stSidebar"] button [data-testid="stMarkdownContainer"] {
    justify-content: flex-start !important;
    text-align: left !important;
    width: 100% !important;
}
section[data-testid="stSidebar"] button[kind="secondary"],
section[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"] {
    background-color: transparent !important;
    color: #c9d1d9 !important;
}
section[data-testid="stSidebar"] button[kind="secondary"]:hover,
section[data-testid="stSidebar"] button[data-testid="stBaseButton-secondary"]:hover {
    background-color: rgba(49, 51, 59, 0.55) !important;
}
section[data-testid="stSidebar"] button[kind="primary"],
section[data-testid="stSidebar"] button[data-testid="stBaseButton-primary"] {
    background-color: #31333B !important;
    color: #ffffff !important;
    font-weight: 600 !important;
}
div[data-testid="stButtonGroup"] {
    justify-content: flex-end !important;
    gap: 4px !important;
}
div[data-testid="stButtonGroup"] button {
    border: none !important;
    box-shadow: none !important;
    border-radius: 8px !important;
    background-color: transparent !important;
    color: #8b949e !important;
    cursor: pointer !important;
    padding: 0.35rem 0.75rem !important;
}
div[data-testid="stButtonGroup"] button * {
    pointer-events: none !important;
}
div[data-testid="stButtonGroup"] button:hover {
    background-color: rgba(49, 51, 59, 0.5) !important;
    color: #f0f2f6 !important;
}
div[data-testid="stButtonGroup"] button[aria-pressed="true"],
div[data-testid="stButtonGroup"] button[aria-checked="true"] {
    background-color: #31333B !important;
    color: #ffffff !important;
    font-weight: 600 !important;
}
.app-brand {
    display: flex;
    align-items: center;
    justify-content: flex-start;
    gap: 8px;
    font-size: 0.92rem;
    font-weight: 600;
    color: #8b949e;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    padding-top: 0.42rem;
    padding-left: 2.3rem;
}
.topbar-divider {
    border-bottom: 1px solid rgba(255, 255, 255, 0.12);
    margin-top: 0.35rem;
    margin-bottom: 1.2rem;
}
iframe[title="streamlit_folium.st_folium"] {
    filter: grayscale(85%) contrast(92%) brightness(95%);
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
    display: flex;
    align-items: center;
    gap: 6px;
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
.material-symbols-outlined {
    font-size: 1.05rem;
    vertical-align: middle;
}
</style>
"""
)


if "lang" not in st.session_state:
    st.session_state.lang = "it"
if "page" not in st.session_state:
    st.session_state.page = "app"
if "pin_lat" not in st.session_state:
    st.session_state.pin_lat = 46.2389
if "pin_lon" not in st.session_state:
    st.session_state.pin_lon = 9.6361
if "map_zoom" not in st.session_state:
    st.session_state.map_zoom = 12
if "nome_posto" not in st.session_state:
    st.session_state.nome_posto = "Val Masino"
if "meteo_14d" not in st.session_state:
    st.session_state.meteo_14d = None

L = TEXTS[st.session_state.lang]

with st.sidebar:
    if st.button(
        L["nav_app"],
        icon=":material/landscape:",
        type="primary" if st.session_state.page == "app" else "secondary",
        use_container_width=True
    ):
        st.session_state.page = "app"
        st.rerun()
    if st.button(
        L["nav_faq"],
        icon=":material/help_outline:",
        type="primary" if st.session_state.page == "faq" else "secondary",
        use_container_width=True
    ):
        st.session_state.page = "faq"
        st.rerun()
    if st.button(
        L["nav_contact"],
        icon=":material/mail:",
        type="primary" if st.session_state.page == "contact" else "secondary",
        use_container_width=True
    ):
        st.session_state.page = "contact"
        st.rerun()


tb_brand, tb_lang = st.columns([4.2, 1.8])

with tb_brand:
    st.markdown(
        """
<div class="app-brand">
<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#21fff8" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 3 22 20 2 20"></polygon><polyline points="8 14 12 10 15 13"></polyline></svg>
<span>Climbing Condies &nbsp;·&nbsp; Outdoor Friction Lab</span>
</div>
""",
        unsafe_allow_html=True
    )

with tb_lang:
    lang_opts = ["ITA", "ENG"]
    current_opt = "ITA" if st.session_state.lang == "it" else "ENG"
    lang_sel = st.segmented_control(
        "Language",
        options=lang_opts,
        default=current_opt,
        selection_mode="single",
        label_visibility="collapsed"
    )
    if lang_sel:
        new_lang = "it" if lang_sel == "ITA" else "en"
        if new_lang != st.session_state.lang:
            st.session_state.lang = new_lang
            st.rerun()

st.markdown('<div class="topbar-divider"></div>', unsafe_allow_html=True)

if st.session_state.page == "faq":
    with st.container(border=True):
        if st.session_state.lang == "en":
            st.markdown(FAQ_EN_MARKDOWN)
        else:
            if os.path.exists("README.md"):
                with open("README.md", "r", encoding="utf-8") as f:
                    readme_txt = f.read()
                if "## Avvio in locale" in readme_txt:
                    readme_txt = readme_txt.split("## Avvio in locale")[0].strip()
                st.markdown(readme_txt)
            else:
                st.warning("File README.md non trovato nella directory principale.")
    st.stop()

if st.session_state.page == "contact":
    with st.container(border=True):
        st.subheader(L["contact_title"])
        st.write(L["contact_sub"])

        # INCOLLA QUI IL LINK DEL TUO MODULO GOOGLE (es. "https://forms.gle...")
        GOOGLE_FORM_URL = ""

        if GOOGLE_FORM_URL:
            st.link_button(L["gform_btn"], GOOGLE_FORM_URL, icon=":material/edit_note:", type="primary")
        else:
            st.info(
                "Inserisci il link del tuo Modulo Google nella variabile `GOOGLE_FORM_URL` in `app.py` per attivare il pulsante qui sopra."
                if st.session_state.lang == "it" else
                "Paste your Google Form link into the `GOOGLE_FORM_URL` variable in `app.py` to activate the button above."
            )
    st.stop()


@st.cache_resource
def get_openmeteo_client():
    cache_session = requests_cache.CachedSession(".cache", expire_after=900)
    retry_session = retry(cache_session, retries=5, backoff_factor=0.2)
    return openmeteo_requests.Client(session=retry_session)

@st.cache_data(ttl=3600)
def cerca_localita(nome: str, lang: str):
    endpoint = "".join(["https://", "geocoding-api.", "open-meteo", ".com/v1/search"])
    params = {"name": nome, "count": 5, "language": lang, "format": "json"}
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

# ==========================================================
# SEZIONE 1: LOCALITÀ
# ==========================================================
with st.container(border=True):
    st.subheader(L["sec1_title"])
    col_search, col_map = st.columns([1, 2])

    with col_search:
        query = st.text_input(L["search_label"], placeholder=L["search_ph"])
        if query:
            try:
                risultati = cerca_localita(query, st.session_state.lang)
                if risultati:
                    opzioni = {
                        f"{r['name']} ({r.get('admin1', '')}, {r.get('country', '')})": r
                        for r in risultati
                    }
                    scelta = st.selectbox(L["select_loc"], list(opzioni.keys()))
                    if st.button(L["center_btn"], use_container_width=True):
                        r_sel = opzioni[scelta]
                        st.session_state.pin_lat = r_sel["latitude"]
                        st.session_state.pin_lon = r_sel["longitude"]
                        st.session_state.map_zoom = 13
                        st.session_state.nome_posto = scelta
                        st.rerun()
                else:
                    st.caption(L["no_results"])
            except Exception as e:
                st.error(f"Error: {e}")

        st.caption(f"{L['active_point']}: **{st.session_state.nome_posto}**")

        if st.button(L["analyze_btn"], type="primary", use_container_width=True):
            with st.spinner(L["spinner_msg"]):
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
                    st.error(f"Open-Meteo Error: {e}")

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
            fill_opacity=0.95
        ).add_to(m)

        map_data = st_folium(m, height=270, use_container_width=True, key="mappa_settore")
        if map_data and map_data.get("last_clicked"):
            clicked_lat = map_data["last_clicked"]["lat"]
            clicked_lon = map_data["last_clicked"]["lng"]
            if abs(clicked_lat - st.session_state.pin_lat) > 0.0001 or abs(clicked_lon - st.session_state.pin_lon) > 0.0001:
                st.session_state.pin_lat = clicked_lat
                st.session_state.pin_lon = clicked_lon
                st.session_state.nome_posto = f"{round(clicked_lat, 4)}, {round(clicked_lon, 4)}"
                st.rerun()

# ==========================================================
# SEZIONI 2 & 3: LA LINEA D'ARRAMPICATA E IL CLIMBER
# ==========================================================
col_linea, col_climber = st.columns(2)

with col_linea:
    with st.container(border=True):
        st.subheader(L["sec2_title"])
        rock_keys = list(L["rocks"].keys())
        rock_key = st.selectbox(
            L["rock_label"],
            options=rock_keys,
            format_func=lambda k: L["rocks"][k]
        )
        micro_keys = list(MICROCLIMA_CONFIG.keys())
        micro_key = st.selectbox(
            L["micro_label"],
            options=micro_keys,
            format_func=lambda k: MICROCLIMA_CONFIG[k][st.session_state.lang]
        )
        c_exp, c_prese = st.columns(2)
        sun_key = c_exp.radio(
            L["sun_label"],
            options=["shade", "sun"],
            format_func=lambda k: L["sun_opts"][k]
        )
        holds_key = c_prese.radio(
            L["holds_label"],
            options=["edges", "slopers"],
            format_func=lambda k: L["holds_opts"][k]
        )

with col_climber:
    with st.container(border=True):
        st.subheader(L["sec3_title"])
        sweat_options = list(L["sweat_levels"].keys())
        sudorazione_label = st.select_slider(
            L["sweat_label"],
            options=sweat_options,
            value=sweat_options[2]
        )
        sudorazione = L["sweat_levels"][sudorazione_label]
        st.caption(L["sweat_caption"])

# ==========================================================
# SEZIONE 4: RISULTATI DEL MODELLO
# ==========================================================
dati_caricati = st.session_state.meteo_14d

st.markdown(f"### {L['res_title']}")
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
            f"{L['real_data']}: **{dati_caricati['fonte']}** · "
            f"{L['recorded_at']}: {dati_caricati['now_dt'].strftime('%d/%m/%Y %H:%M')} · "
            f"{L['rain_24h']}: {rain_24} mm"
        )
    else:
        temp, ur, vento, rad, rain_24 = 9.0, 55, 12, 350, 0.0
        past_t = [6.0, 5.0, 4.5, 5.5, 7.0, 8.5, 9.0]
        st.caption(L["sim_caption"])

    score, vpd, dp, t_roccia, spread_r, vento_eff, note = calcola_friction_fisico(
        temp, ur, vento, rad, past_t, rain_24, (sun_key == "sun"), rock_key, sudorazione, micro_key, lang=st.session_state.lang
    )

    if holds_key == "slopers" and score < 85:
        score = max(0, score - 5)
        note.append(L["sloper_note"])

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
            st.success(L["verdict_send"], icon=":material/local_fire_department:")
        elif score >= 60:
            st.info(L["verdict_good"], icon=":material/thumb_up:")
        elif score >= 40:
            st.warning(L["verdict_fair"], icon=":material/warning:")
        else:
            st.error(L["verdict_poor"], icon=":material/water_drop:")

    with c_metrics:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(L["m_rock"], f"{t_roccia} °C", delta=f"{round(t_roccia - temp, 1)}° {L['vs_air']}", delta_color="off")
        m2.metric(L["m_air"], f"{temp} °C")
        m3.metric("VPD", f"{vpd} kPa")
        m4.metric(L["m_wind"], f"{vento_eff} km/h")

        if note:
            for n in note:
                st.write(f"• {n}")

    if dati_caricati:
        st.divider()
        with st.expander(L["expander_title"], expanded=True):
            df_sim = simula_serie_temporale(
                dati_caricati["df_hourly"], (sun_key == "sun"), rock_key, sudorazione, micro_key, lang=st.session_state.lang
            )
            now_dt = dati_caricati["now_dt"]
            df_storico = df_sim[df_sim["time"] <= now_dt].copy()
            df_futuro = df_sim[df_sim["time"] >= now_dt].copy()

            tab_future, tab_past = st.tabs([L["tab_future"], L["tab_past"]])

            with tab_future:
                solo_diurne = st.checkbox(L["daytime_only"], value=True, key="chk_diurne")
                df_f_view = df_futuro.copy()
                if solo_diurne:
                    df_f_view = df_f_view[(df_f_view["time"].dt.hour >= 8) & (df_f_view["time"].dt.hour <= 19)]

                if not df_f_view.empty:
                    migliore = df_f_view.loc[df_f_view["Friction_Score"].idxmax()]
                    best_dt = migliore["time"]
                    nome_giorno = L["days"][best_dt.weekday()]
                    data_str = f"{nome_giorno} {best_dt.strftime('%d/%m')} · {L['at_hour']} {best_dt.strftime('%H:%M')}"

                    st.markdown(
                        f"""
<div class="best-window-banner">
<div class="best-window-title">
<svg width="18" height="18" viewBox="0 -960 960 960" fill="#21fff8"><path d="M280-120v-80h160v-124q-49-11-87.5-41.5T296-442q-75-9-125.5-65.5T120-640v-40q0-33 23.5-56.5T200-760h80v-80h400v80h80q33 0 56.5 23.5T840-680v40q0 76-50.5 132.5T664-442q-18 46-56.5 76.5T520-324v124h160v80H280Zm0-408v-152h-80v40q0 38 22 68.5t58 43.5Zm200 128q50 0 85-35t35-85v-240H360v240q0 50 35 85t85 35Zm200-128q36-13 58-43.5t22-68.5v-40h-80v152Zm-200-52Z"/></svg>
<span>{L['best_win_title']}</span>
</div>
<div class="best-window-main">{data_str} &nbsp;—&nbsp; <span style="color:#21fff8;">Score {int(migliore['Friction_Score'])}/100</span></div>
<div style="font-size:0.88rem; opacity:0.85; margin-top:0.2rem;">{L['est_rock']}: <b>{migliore['T_roccia']}°C</b> &nbsp;|&nbsp; VPD: <b>{migliore['VPD']} kPa</b> &nbsp;|&nbsp; {L['m_air']}: <b>{round(float(migliore['T_aria']), 1)}°C</b></div>
</div>
""",
                        unsafe_allow_html=True
                    )

                df_f_idx = df_f_view.set_index("time")
                st.markdown(L["chart_score_f"])
                st.area_chart(df_f_idx[["Friction_Score"]], color="#21fff8", height=220)

                g1, g2 = st.columns(2)
                with g1:
                    st.markdown(L["chart_temp"])
                    st.line_chart(df_f_idx[["T_aria", "T_roccia"]], height=200)
                with g2:
                    st.markdown(L["chart_rain_vpd"])
                    st.bar_chart(df_f_idx[["Pioggia_mm"]], height=100)
                    st.line_chart(df_f_idx[["VPD"]], height=100)

            with tab_past:
                st.caption(L["past_caption"])
                df_p_idx = df_storico.set_index("time")
                st.markdown(L["chart_score_p"])
                st.area_chart(df_p_idx[["Friction_Score"]], color="#21fff8", height=220)

                g1, g2 = st.columns(2)
                with g1:
                    st.markdown(L["chart_temp"])
                    st.line_chart(df_p_idx[["T_aria", "T_roccia"]], height=200)
                with g2:
                    st.markdown(L["chart_rain_vpd"])
                    st.bar_chart(df_p_idx[["Pioggia_mm"]], height=100)
                    st.line_chart(df_p_idx[["VPD"]], height=100)
