<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/helios_oracle/brand/dark_logo@2x.png">
    <img alt="Helios Oracle" src="custom_components/helios_oracle/brand/logo@2x.png" height="96">
  </picture>
</p>

# Helios Oracle

**PV forecast for Home Assistant – any number of planes, powered by [Open-Meteo](https://open-meteo.com).**
**PV-Prognose für Home Assistant – beliebig viele Flächen, Daten von [Open-Meteo](https://open-meteo.com).**

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-muhkuh666-FFDD00?logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/muhkuh666)

---

## 🇬🇧 English

### Features
- **Free, no account, no API key** – irradiance on your exact module plane (Global Tilted Irradiance) from Open-Meteo
- **Unlimited planes** – roof east/west, garage, balcony… each with tilt, azimuth, kWp, inverter limit, losses, temperature coefficient and a correction factor
- Add, edit and delete planes at any time in the UI (no YAML)
- **15-minute resolution**, choice of weather model (DWD ICON-D2/EU, ECMWF, GFS, …)
- Physical PV model: cell temperature (Faiman, incl. wind), temperature losses, system losses, inverter clipping per plane and for the whole site
- **Energy dashboard** support (solar forecast)
- Sensors for the whole site *and* per plane; full forecast series as attribute (`forecast`) for cards
- Keeps the last forecast for up to 6 h if Open-Meteo is unreachable
- 🧠 **Self-learning** – link the actual power sensor of a plane and Helios Oracle learns shading, soiling and model bias by sun position (see below)
- 📊 **Forecast range** – pessimistic / optimistic (P10 / P90) from the Open-Meteo ensemble, as sensors and in the `forecast` attribute (`lo` / `hi`)
- ❄️ **Snow detection** – with snow on the ground and frost the forecast is lowered and learning pauses
- 🔋 **Planning** – *Battery full at*, *best time window* today/tomorrow (for dishwasher, washing machine, …) and *surplus remaining today*, using a learned household load profile

### Installation
1. HACS → ⋮ → *Custom repositories* → `https://github.com/muhkuh666/helios-oracle`, category **Integration**
2. Install **Helios Oracle**, restart Home Assistant
3. *Settings → Devices & services → Add integration → Helios Oracle*

### Configuration
| Step | What |
|---|---|
| Site | Name + location (defaults to your HA home) |
| First plane | Tilt, azimuth, kWp, … |
| More planes | Integration page → **Add PV plane** |
| Edit plane | ⋮ next to the plane → *Reconfigure* |
| Options | Weather model, forecast days, update interval, total AC limit, self-learning + half-life, optional API key |

**Azimuth uses compass bearing:** 0° = N, 90° = E, 180° = S, 270° = W.

### Sensors
Site: power now, power in 1 h, energy this hour / next 60 min / today / remaining today / tomorrow / day after tomorrow, peak power + peak time today & tomorrow.
Per plane: power now, energy today / remaining today / tomorrow, peak time today.

### Energy dashboard
*Settings → Dashboards → Energy → Solar panels → your production sensor → Forecast production → Helios Oracle.*

### 🧠 Self-learning
Give a plane an **actual power sensor** (W or kW, e.g. the PV1/PV2 string power of your inverter) – in the plane settings.

Every 15 minutes the measured energy is compared with the raw forecast. **Direct and diffuse light are learned separately**: a tree only blocks the *direct* sun, so sunny slots train the **sky map** (sun azimuth × elevation, 10° × 5° bins), while overcast slots train one *diffuse factor* per plane. On a cloudy day the morning shade therefore no longer cuts the forecast. Weather errors are random and average out; what stays is systematic – the tree that shades the morning sun, the chimney at 4 pm in winter, soiling or a too optimistic kWp value. Future intervals are multiplied by the learned factor of their sun position, then inverter limits are applied.

- Starts neutral (factor 1.0) and only moves with enough evidence
- Old observations fade with a configurable **half-life** (default 30 days) → follows the seasons
- Clipped slots, dawn/dusk and sensor gaps are ignored – and, with a battery SoC sensor, every slot in which the battery was full (the inverter may have curtailed)
- Learned data survives restarts; **Reset learning** button per plane
- New sensors per plane: *Learned correction now* (attribute `sky_map` for cards), *Forecast error yesterday* (with/without learning, 14-day `history`), *Learning samples*
- 🗺️ **Sky map image per plane** (`image.<plane>_sky_map`): learned factors drawn over the sky – red = less than forecast (shading), blue = more; with today's sun path, summer/winter paths, the current sun and your plane's orientation. Open it from the entity or put it on a dashboard with a *Picture entity* card.

<p align="center"><img src="docs/skymap-example.png" width="360" alt="Sky map example"></p>
- ⚠️ Zero-export / battery-full curtailment lowers the actual power without the plane being shaded – if your system curtails often, use a longer half-life or disable learning for that plane

### 🔋 Battery & household (options → second page)
| Option | |
|---|---|
| Battery SoC sensor, capacity, max. power, "full from" %, minimum % | enables *Battery full at* and the 48 h plan, pauses learning while full |
| Household load sensor (W/kW) | learns a typical day profile (15-min slots, 14-day half-life) |
| Base load | used until the profile is learned / without load sensor |
| Window length | for *Best time window* |

Sensors: **Battery full at** (attribute `soc_forecast`), **Best time window today / tomorrow** (start; attributes `end`, `pv_kwh`, `surplus_kwh`), **Surplus remaining today**. The window maximises the PV energy *above* the household load – ideal as a trigger for appliances.

---

## 🇩🇪 Deutsch

### Funktionen
- **Kostenlos, ohne Konto und ohne API-Key** – Strahlung direkt auf deine Modulebene (Global Tilted Irradiance) von Open-Meteo
- **Beliebig viele Flächen** – Dach Ost/West, Garage, Balkonkraftwerk … jeweils mit Neigung, Azimut, kWp, Wechselrichter-Grenze, Verlusten, Temperaturkoeffizient und Korrekturfaktor
- Flächen jederzeit in der Oberfläche hinzufügen, ändern, löschen (kein YAML)
- **15-Minuten-Auflösung**, Wettermodell wählbar (DWD ICON-D2/EU, ECMWF, GFS …)
- Physikalisches PV-Modell: Zelltemperatur (Faiman, inkl. Wind), Temperaturverluste, Systemverluste, Abregelung pro Fläche und für die ganze Anlage
- Unterstützung für das **Energie-Dashboard**
- Sensoren für die Gesamtanlage *und* jede Fläche; komplette Prognosekurve als Attribut (`forecast`) für Karten
- Behält die letzte Prognose bis zu 6 h, falls Open-Meteo nicht erreichbar ist
- 🧠 **Selbstlernend** – verknüpfe den Ist-Leistungssensor einer Fläche, und Helios Oracle lernt Verschattung, Verschmutzung und Modellabweichungen nach Sonnenstand (siehe unten)
- 📊 **Prognose-Bandbreite** – pessimistisch / optimistisch (P10 / P90) aus dem Open-Meteo-Ensemble, als Sensoren und im Attribut `forecast` (`lo` / `hi`)
- ❄️ **Schnee-Erkennung** – bei Schnee und Frost wird die Prognose abgesenkt und das Lernen pausiert
- 🔋 **Planung** – *Batterie voll um*, *bestes Zeitfenster* heute/morgen (für Spül-, Waschmaschine …) und *Überschuss heute verbleibend*, mit gelerntem Verbrauchsprofil des Hauses

### Installation
1. HACS → ⋮ → *Benutzerdefinierte Repositories* → `https://github.com/muhkuh666/helios-oracle`, Kategorie **Integration**
2. **Helios Oracle** installieren, Home Assistant neu starten
3. *Einstellungen → Geräte & Dienste → Integration hinzufügen → Helios Oracle*

### Einrichtung
| Schritt | Was |
|---|---|
| Standort | Name + Standort (vorbelegt mit deinem HA-Zuhause) |
| Erste Fläche | Neigung, Azimut, kWp … |
| Weitere Flächen | Integrationsseite → **PV-Fläche hinzufügen** |
| Fläche ändern | ⋮ neben der Fläche → *Neu konfigurieren* |
| Optionen | Wettermodell, Prognosetage, Intervall, Gesamt-AC-Grenze, Selbstlernen + Halbwertszeit, optionaler API-Key |

**Azimut als Kompassrichtung:** 0° = Nord, 90° = Ost, 180° = Süd, 270° = West.

### Sensoren
Anlage: Leistung jetzt, Leistung in 1 h, Energie diese Stunde / nächste 60 min / heute / heute verbleibend / morgen / übermorgen, Spitzenleistung + Spitzenzeit heute & morgen.
Pro Fläche: Leistung jetzt, Energie heute / heute verbleibend / morgen, Spitzenzeit heute.

### Energie-Dashboard
*Einstellungen → Dashboards → Energie → Solarmodule → dein Erzeugungssensor → Prognostizierte Produktion → Helios Oracle.*

### 🧠 Selbstlernen
Gib einer Fläche in ihren Einstellungen einen **Ist-Leistungssensor** (W oder kW, z. B. die PV1/PV2-Strangleistung deines Wechselrichters).

Alle 15 Minuten wird die gemessene Energie mit der Rohprognose verglichen. **Direkt- und Diffuslicht werden getrennt gelernt**: Ein Baum blockiert nur die *direkte* Sonne – sonnige Zeiten trainieren die **Himmelskarte** (Sonnenazimut × Sonnenhöhe, Felder 10° × 5°), bewölkte Zeiten einen *Diffusfaktor* pro Fläche. An trüben Tagen kürzt der Morgenschatten die Prognose deshalb nicht mehr. Wetterfehler sind zufällig und mitteln sich heraus; übrig bleibt das Systematische – der Baum, der die Morgensonne verschattet, der Schornstein um 16 Uhr im Winter, Verschmutzung oder ein zu optimistischer kWp-Wert. Künftige Intervalle werden mit dem gelernten Faktor ihres Sonnenstands multipliziert, danach greifen die Wechselrichter-Grenzen.

- Startet neutral (Faktor 1,0) und bewegt sich erst bei genug Daten
- Alte Beobachtungen verblassen mit einstellbarer **Halbwertszeit** (Standard 30 Tage) → folgt den Jahreszeiten
- Abgeregelte Zeiten, Dämmerung und Sensorlücken werden ignoriert – und mit Batterie-Ladestandssensor jede Viertelstunde, in der die Batterie voll war (Wechselrichter regelt evtl. ab)
- Gelerntes übersteht Neustarts; Button **Lernen zurücksetzen** pro Fläche
- Neue Sensoren pro Fläche: *Gelernte Korrektur jetzt* (Attribut `sky_map` für Karten), *Prognoseabweichung gestern* (mit/ohne Lernen, 14-Tage-`history`), *Lern-Stichproben*
- 🗺️ **Himmelskarte als Bild pro Fläche** (`image.<fläche>_himmelskarte`): die gelernten Faktoren über den Himmel gezeichnet – rot = weniger als Prognose (Verschattung), blau = mehr; dazu die heutige Sonnenbahn, Sommer-/Winterbahn, die Sonne jetzt und die Ausrichtung der Fläche. Öffnen über die Entität oder mit einer *Bild-Entität*-Karte ins Dashboard legen.
- ⚠️ Nulleinspeisung/Abregelung bei voller Batterie senkt die Ist-Leistung, ohne dass die Fläche verschattet ist – wenn deine Anlage oft abregelt, längere Halbwertszeit wählen oder Lernen für die Fläche weglassen

### 🔋 Batterie & Haushalt (Optionen → zweite Seite)
| Option | |
|---|---|
| Batterie-Ladestand, Kapazität, max. Leistung, „voll ab“ %, Mindest-% | aktiviert *Batterie voll um* und den 48-h-Fahrplan, pausiert das Lernen bei voller Batterie |
| Hausverbrauch (W/kW) | lernt ein typisches Tagesprofil (15-min-Raster, 14 Tage Halbwertszeit) |
| Grundlast | gilt, bis das Profil gelernt ist / ohne Verbrauchssensor |
| Fensterlänge | für *Bestes Zeitfenster* |

Sensoren: **Batterie voll um** (Attribut `soc_forecast`), **Bestes Zeitfenster heute / morgen** (Beginn; Attribute `end`, `pv_kwh`, `surplus_kwh`), **Überschuss heute verbleibend**. Das Fenster maximiert die PV-Energie *über* dem Hausverbrauch – ideal als Auslöser für Geräte.

---

### Attribute `forecast` (for cards / für Karten)
```yaml
forecast:
  - t: "2026-12-04T10:00:00+00:00"   # interval start (UTC)
    w: 1840                          # mean power in W
    lo: 950                          # pessimistic (P10), with forecast range on
    hi: 2310                         # optimistic (P90)
```

The sensor *Surplus remaining today* also carries `plan`: the expected operating mode for today and tomorrow (one entry per 15 min: `m` = `charge` · `export` · `discharge` · `import` · `idle`, plus `pv`, `load` and the simulated `soc`) – drawn by the energy clock of the card. And `load_profile`: 96 values (W), the typical household load per 15-minute slot – used by the [Helios Oracle Card](https://github.com/muhkuh666/helios-oracle-card).

## Roadmap
- [x] Self-learning correction from actual production / Selbstlernende Korrektur aus Ist-Werten (0.2.0)
- [x] Direct/diffuse split, curtailment pause, battery & time-window planning / Direkt-/Diffus-Trennung, Abregelungspause, Batterie- & Zeitfenster-Planung (0.4.0)
- [x] Forecast range P10/P90, snow detection / Prognose-Bandbreite, Schnee-Erkennung (0.5.0)
- [ ] Model ensemble / Modell-Ensemble
- [ ] Matching dashboard card / Passende Dashboard-Karte

## Credits
Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0). The free API is for non-commercial use. / Die kostenlose API ist für nicht-kommerzielle Nutzung.

☕ [Buy Me a Coffee](https://buymeacoffee.com/muhkuh666)

MIT © muhkuh666
