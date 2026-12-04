# ☀️ Helios Oracle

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
| Options | Weather model, forecast days, update interval, total AC limit, optional API key |

**Azimuth uses compass bearing:** 0° = N, 90° = E, 180° = S, 270° = W.

### Sensors
Site: power now, power in 1 h, energy this hour / next 60 min / today / remaining today / tomorrow / day after tomorrow, peak power + peak time today & tomorrow.
Per plane: power now, energy today / remaining today / tomorrow, peak time today.

### Energy dashboard
*Settings → Dashboards → Energy → Solar panels → your production sensor → Forecast production → Helios Oracle.*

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
| Optionen | Wettermodell, Prognosetage, Intervall, Gesamt-AC-Grenze, optionaler API-Key |

**Azimut als Kompassrichtung:** 0° = Nord, 90° = Ost, 180° = Süd, 270° = West.

### Sensoren
Anlage: Leistung jetzt, Leistung in 1 h, Energie diese Stunde / nächste 60 min / heute / heute verbleibend / morgen / übermorgen, Spitzenleistung + Spitzenzeit heute & morgen.
Pro Fläche: Leistung jetzt, Energie heute / heute verbleibend / morgen, Spitzenzeit heute.

### Energie-Dashboard
*Einstellungen → Dashboards → Energie → Solarmodule → dein Erzeugungssensor → Prognostizierte Produktion → Helios Oracle.*

---

### Attribute `forecast` (for cards / für Karten)
```yaml
forecast:
  - t: "2026-12-04T10:00:00+00:00"   # interval start (UTC)
    w: 1840                          # mean power in W
```

## Roadmap
- [ ] Self-learning correction from actual production (shading, soiling) / Selbstlernende Korrektur aus Ist-Werten
- [ ] Model ensemble / Modell-Ensemble
- [ ] Matching dashboard card / Passende Dashboard-Karte

## Credits
Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0). The free API is for non-commercial use. / Die kostenlose API ist für nicht-kommerzielle Nutzung.

☕ [Buy Me a Coffee](https://buymeacoffee.com/muhkuh666)

MIT © muhkuh666
