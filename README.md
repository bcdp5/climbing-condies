# Climbing Condies

**Climbing Condies** è una web app sviluppata in Python e Streamlit per stimare la qualità delle condizioni di aderenza (*friction*) nell'arrampicata outdoor e nel bouldering. 

Invece di limitarsi alla temperatura dell'aria, l'algoritmo stima la **temperatura superficiale della roccia**, il **Deficit di Pressione di Vapore (VPD)** e gli effetti del **microclima del masso** combinando dati meteorologici reali, storico degli ultimi 7 giorni e previsioni a 7 giorni tramite le API di [Open-Meteo](https://open-meteo.com).

---

## Come viene calcolato il Friction Score (0 – 100)

Il modello parte da un punteggio ideale di **100 punti** e applica penalità o bonus basati su cinque fenomeni fisici legati all'interazione tra pelle, gomma delle scarpette e roccia.

### 1. Inerzia Termica e Temperatura della Roccia ($T_{\text{roccia}}$)
La roccia risponde lentamente alle variazioni termiche dell'aria e subisce l'irraggiamento solare diretto.
* **Inerzia termica (24h):** viene calcolata una media ponderata esponenziale delle temperature dell'aria delle ultime 24 ore (dando peso maggiore alle ore più recenti), corretta da un offset termico legato al contatto con il suolo o alla copertura arborea.
* **Irraggiamento solare:** se il masso è esposto al *Sole diretto*, la radiazione solare ($W/m^2$) incrementa $T_{\text{roccia}}$ in base al coefficiente di assorbimento (albedo inverso) del litotipo (es. *Porfido/Basalto* scuro scalda più del *Calcare* chiaro) e al filtro della vegetazione.
* **Reologia della gomma:** sotto $1^\circ\text{C}$ la mescola delle scarpette si irrigidisce perdendo grip meccanico; oltre la soglia ottimale ($T_{\text{ideale}}$, che scende da $9.5^\circ\text{C}$ a $5.1^\circ\text{C}$ all'aumentare della sudorazione del climber) la gomma si ammorbidisce e aumenta la sudorazione da contatto.

### 2. Vapor Pressure Deficit (VPD)
Il **VPD** (espresso in $\text{kPa}$) misura la capacità dell'aria di far evaporare il sudore dai polpastrelli:
$$\text{VPD} = e_s(T_{\text{aria}}) - e_a$$
dove $e_s$ è la pressione di vapore saturo (equazione di Tetens) ed $e_a = e_s \cdot \frac{\text{UR}}{100}$ è la pressione di vapore reale.
* Il VPD ideale varia dinamicamente con la sudorazione soggettiva del climber (da $\approx 0.40\text{ kPa}$ per mani secche a $\approx 0.84\text{ kPa}$ per mani molto sudate).
* Valori $< 0.25\text{ kPa}$ indicano aria quasi satura (il sudore non evapora); valori $> 1.40\text{ kPa}$ possono causare pelle "vitrea" e scivolosa in chi ha cute molto secca.

### 3. Rischio Condensa e Punto di Rugiada ($DP$)
Il punto di rugiada viene ricavato tramite l'approssimazione di *Magnus-Tetens* e confrontato direttamente con la **temperatura stimata della roccia** ($\Delta T = T_{\text{roccia}} - DP$):
* **$\Delta T < 1.5^\circ\text{C}$:** allerta condensa ($-35$ punti), formazione di un velo d'acqua invisibile sulla superficie fredda.
* **$1.5^\circ\text{C} \le \Delta T < 3.5^\circ\text{C}$:** scarto ridotto ($-15$ punti), aderenza compromessa sugli svasi.

### 4. Microclima del Masso e Ventilazione Reale
Il contesto intorno al masso modula vento, sole e umidità proveniente dal terreno:
* **Isolato / Sopra terra:** riceve il $100\%$ del vento rilevato, massima evaporazione e asciugatura rapida.
* **Coperto da alberi o altri massi:** vento attenuato al $65\%$, sole filtrato al $45\%$, leggero raffreddamento dal suolo ($-1.0^\circ\text{C}$).
* **Parzialmente interrato in bosco fitto:** vento frenato al $35\%$, raffreddamento da contatto col terreno ($-2.2^\circ\text{C}$) e penalità aggiuntiva per risalita capillare dell'umidità.

Una brezza effettiva sul masso compresa tra **8 e 25 km/h** fornisce un bonus di aderenza favorendo l'evaporazione convettiva.

### 5. Storico Piogge (24h) e Tipo di Roccia
L'accumulo di pioggia nelle 24 ore precedenti viene pesato in base al microclima e al tipo di roccia, con una penalità severa sull'**Arenaria** (dove l'umidità assorbita nei pori indebolisce la struttura minerale e aumenta il rischio di rottura delle prese).

---

## Avvio in locale

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```
