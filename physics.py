import math
import pandas as pd

MICROCLIMA_CONFIG = {
    "exposed": {
        "it": "Esposta / Sopra terra (aperta o pietraia)",
        "en": "Exposed / Above ground (open or talus)",
        "offset_t_suolo": 0.0,
        "fattore_vento": 1.0,
        "filtro_sole": 1.0,
        "moltiplicatore_pioggia": 0.8,
        "penalita_umidita_suolo": 0.0
    },
    "covered": {
        "it": "Coperta da alberi o strapiombi (bosco rado / tetto)",
        "en": "Sheltered by trees or overhangs (sparse woods / roof)",
        "offset_t_suolo": -1.0,
        "fattore_vento": 0.65,
        "filtro_sole": 0.45,
        "moltiplicatore_pioggia": 1.15,
        "penalita_umidita_suolo": 4.0
    },
    "low_woods": {
        "it": "Bassa / Parzialmente interrata in bosco fitto",
        "en": "Low / Partially embedded in dense forest",
        "offset_t_suolo": -2.2,
        "fattore_vento": 0.35,
        "filtro_sole": 0.15,
        "moltiplicatore_pioggia": 1.6,
        "penalita_umidita_suolo": 10.0
    }
}

def calcola_pressione_vapore_satura(temp_c: float) -> float:
    return 0.61078 * math.exp((17.27 * temp_c) / (temp_c + 237.3))

def calcola_dew_point(temp_c: float, ur: float) -> float:
    ur_safe = max(1.0, min(100.0, float(ur)))
    a, b = 17.625, 243.04
    alpha = math.log(ur_safe / 100.0) + ((a * temp_c) / (b + temp_c))
    return (b * alpha) / (a - alpha)

def stima_temperatura_roccia(temp_attuale: float, past_temps: list, radiazione_w_m2: float, is_sunny: bool, rock_key: str, micro: dict) -> float:
    if past_temps:
        pesi = [math.exp(i * 0.12) for i in range(len(past_temps))]
        t_inerzia = sum(t * w for t, w in zip(past_temps, pesi)) / sum(pesi)
    else:
        t_inerzia = temp_attuale

    t_base = t_inerzia + micro["offset_t_suolo"]

    fattore_assorbimento = {
        "porphyry": 0.016,
        "granite": 0.013,
        "sandstone": 0.012,
        "limestone": 0.009
    }.get(rock_key, 0.012)

    delta_sole = 0.0
    if is_sunny and radiazione_w_m2 > 0:
        delta_sole = radiazione_w_m2 * fattore_assorbimento * micro["filtro_sole"]

    return round(t_base + delta_sole, 1)

def calcola_friction_fisico(temp_aria, ur, vento, radiazione, past_temps, pioggia_24h, is_sunny, rock_key, sudorazione, micro_key, lang="it"):
    micro = MICROCLIMA_CONFIG[micro_key]

    e_s = calcola_pressione_vapore_satura(temp_aria)
    e_a = e_s * (ur / 100.0)
    vpd = round(e_s - e_a, 2)

    dp = round(calcola_dew_point(temp_aria, ur), 1)
    t_roccia = stima_temperatura_roccia(temp_aria, past_temps, radiazione, is_sunny, rock_key, micro)
    spread_roccia = round(t_roccia - dp, 1)
    vento_effettivo = round(vento * micro["fattore_vento"], 1)

    score = 100.0
    note = []

    # 1. VPD
    vpd_ideale = 0.40 + (sudorazione - 1) * 0.11
    diff_vpd = abs(vpd - vpd_ideale)
    if vpd < 0.25:
        score -= (0.35 - vpd) * 90
        note.append(
            f"VPD molto basso ({vpd} kPa): aria quasi satura, sudore lento ad evaporare."
            if lang == "it" else
            f"Very low VPD ({vpd} kPa): near-saturated air, sweat evaporates slowly."
        )
    elif vpd > 1.40:
        score -= (vpd - 1.20) * 25
        if sudorazione <= 2:
            note.append(
                f"VPD alto ({vpd} kPa): aria molto secca, rischio pelle vitrea."
                if lang == "it" else
                f"High VPD ({vpd} kPa): very dry air, risk of glassy skin."
            )
    else:
        score -= diff_vpd * 22

    # 2. Temperatura roccia
    t_roccia_ideale = 9.5 - (sudorazione - 1) * 1.1
    if t_roccia < 1.0:
        score -= (1.0 - t_roccia) * 3.5
        note.append(
            f"Roccia gelida ({t_roccia}°C): gomma rigida e dita poco sensibili."
            if lang == "it" else
            f"Freezing rock ({t_roccia}°C): stiff shoe rubber and numb fingers."
        )
    elif t_roccia > t_roccia_ideale:
        score -= (t_roccia - t_roccia_ideale) * (2.0 + sudorazione * 0.35)
        if t_roccia > 18.0:
            note.append(
                f"Roccia calda ({t_roccia}°C): la gomma si ammorbidisce e l'attrito cala."
                if lang == "it" else
                f"Warm rock ({t_roccia}°C): rubber softens and friction drops."
            )

    # 3. Condensa e risalita capillare
    score -= micro["penalita_umidita_suolo"] * (ur / 100.0)
    if spread_roccia < 1.5:
        score -= 35
        note.append(
            f"Allerta condensa! T° roccia ({t_roccia}°C) vicina al punto di rugiada ({dp}°C)."
            if lang == "it" else
            f"Condensation alert! Rock temp ({t_roccia}°C) close to dew point ({dp}°C)."
        )
    elif spread_roccia < 3.5:
        score -= 15
        note.append(
            f"Scarto roccia-rugiada ridotto ({spread_roccia}°C): possibile velo umido."
            if lang == "it" else
            f"Narrow rock-dewpoint spread ({spread_roccia}°C): possible damp film."
        )

    if micro_key == "low_woods" and ur > 70:
        note.append(
            "Linea bassa/interrata nel bosco con alta umidità: possibile risalita capillare."
            if lang == "it" else
            "Low/embedded line in dense forest with high humidity: possible capillary dampness."
        )

    # 4. Vento effettivo sulla linea
    if vento_effettivo < 4.5:
        score -= (4 + sudorazione * 2.2)
        if vento >= 10 and micro["fattore_vento"] < 0.7:
            note.append(
                f"Il riparo frena il vento ({vento_effettivo} km/h sulla linea vs {vento} km/h esterni)."
                if lang == "it" else
                f"Shelter dampens wind ({vento_effettivo} km/h on the line vs {vento} km/h outside)."
            )
        elif vpd < 0.6:
            note.append(
                "Aria stagnante sulla linea: scarsa evaporazione."
                if lang == "it" else
                "Stagnant air on the line: poor evaporation."
            )
    elif 8 <= vento_effettivo <= 25:
        score += (6 + sudorazione * 1.5)
    elif vento_effettivo > 35:
        score -= 10
        note.append(
            "Vento forte sulla linea: raffreddamento eccessivo delle mani."
            if lang == "it" else
            "Strong wind on the line: excessive cooling of hands."
        )

    # 5. Pioggia 24h
    pioggia_pesata = pioggia_24h * micro["moltiplicatore_pioggia"]
    if pioggia_24h > 0.5:
        if rock_key == "sandstone":
            score -= min(50, pioggia_pesata * 8)
            note.append(
                f"⚠️ Pioggia ultime 24h ({pioggia_24h} mm) su arenaria: rischio rottura prese!"
                if lang == "it" else
                f"⚠️ Rain in last 24h ({pioggia_24h} mm) on sandstone: risk of breaking holds!"
            )
        elif rock_key == "granite":
            score -= min(25, pioggia_pesata * 3)
            note.append(
                f"Pioggia recente ({pioggia_24h} mm): possibili colate o muschio umido."
                if lang == "it" else
                f"Recent rain ({pioggia_24h} mm): possible seepage streaks or damp moss."
            )
        else:
            score -= min(30, pioggia_pesata * 4)
            note.append(
                f"Pioggia recente ({pioggia_24h} mm): prese potenzialmente umide."
                if lang == "it" else
                f"Recent rain ({pioggia_24h} mm): holds potentially damp."
            )

    score = max(0, min(100, round(score)))
    return score, vpd, dp, t_roccia, spread_roccia, vento_effettivo, note

def simula_serie_temporale(df_hourly: pd.DataFrame, is_sunny_pref: bool, rock_key: str, sudorazione: int, micro_key: str, lang="it") -> pd.DataFrame:
    risultati = []
    temps = df_hourly["temperature_2m"].tolist()
    precips = df_hourly["precipitation"].tolist()

    for i, row in df_hourly.iterrows():
        start_idx = max(0, i - 24)
        past_t = temps[start_idx:i + 1]
        rain_24 = round(sum(precips[start_idx:i + 1]), 1)

        rad = float(row.get("direct_radiation", 0.0))
        is_sunny_now = bool(is_sunny_pref and rad > 150)

        score, vpd, dp, t_roccia, _, _, _ = calcola_friction_fisico(
            temp_aria=float(row["temperature_2m"]),
            ur=float(row["relative_humidity_2m"]),
            vento=float(row["wind_speed_10m"]),
            radiazione=rad,
            past_temps=past_t,
            pioggia_24h=rain_24,
            is_sunny=is_sunny_now,
            rock_key=rock_key,
            sudorazione=sudorazione,
            micro_key=micro_key,
            lang=lang
        )
        risultati.append({
            "time": row["time"],
            "T_aria": row["temperature_2m"],
            "T_roccia": t_roccia,
            "UR": row["relative_humidity_2m"],
            "VPD": vpd,
            "Pioggia_mm": row["precipitation"],
            "Friction_Score": score
        })

    df_res = pd.DataFrame(risultati)
    df_res["time"] = pd.to_datetime(df_res["time"])
    return df_res
