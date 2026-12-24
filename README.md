# Bluetooth Diesel Heater Control for Windows

[![Latest Release](https://img.shields.io/github/v/release/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows?label=Download&color=38bdf8)](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6)](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Android Companion](https://img.shields.io/badge/Android-Companion%20App-3DDC84)](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control)

> Independent, unofficial app. Not affiliated with, endorsed by or connected to Sunster or any heater manufacturer. Brand names are used only to describe compatibility.

An open-source **Windows 10/11 desktop controller** for **2 kW, 5 kW, and 8 kW Chinese diesel parking heaters** over **Bluetooth Low Energy (BLE)** — ideal for campervans, vanlife, RVs, garages, and workshops. Auto-detects and replaces official phone apps for **Vevor, Sunster, AirHeaterBLE, Hcalory, HeatGenie, Boygu, Mudiro, and HeaterCC / AirHeaterCC**.

- **Download Latest Release:** [Releases page](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest)
- **Windows Installer:** `BluetoothDieselHeaterControl-3.1.0-win64-setup.exe` (installs to `%LOCALAPPDATA%\Programs\BluetoothDieselHeaterControl` with Start Menu & Desktop shortcuts and Add/Remove Programs uninstaller)
- **Portable single-file `.exe`:** `BluetoothDieselHeaterControl-3.1.0-win64.exe`
- **Looking for Android?** See the companion [Bluetooth Diesel Heater Control for Android](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control).

<p align="center">
<img src="docs/screenshots/win-dashboard.png" alt="Version 3.1.0 dashboard: a live cutaway of the heater burning at level 7, with readings, dial and controls on glass panels" width="820">
</p>

<p align="center">
<img src="docs/screenshots/win-fuel.png" alt="Fuel section: the glass tank with fuel left and hours left at each level" width="49%">
<img src="docs/screenshots/win-soot.png" alt="Soot section: inside the burner" width="49%">
<img src="docs/screenshots/win-light.png" alt="The dashboard in the light Ocean look" width="49%">
<img src="docs/screenshots/win-calm.png" alt="Calm mode in the black Forest look: the classic dial with a still drawing of the heater" width="49%">
<img src="docs/screenshots/win-settings.png" alt="Settings with the look picker" width="49%">
<img src="docs/screenshots/win-info.png" alt="Info tab" width="49%">
</p>

## Using it
1. **Close the phone app** (or turn off the phone's Bluetooth). The heater accepts
   only one Bluetooth connection at a time.
2. Start `BluetoothDieselHeaterControl.exe`, click **Find heaters**, pick your heater.
   The app identifies the heater's protocol automatically and remembers it for next time.
3. No heater nearby? Click **Try the demo heater**. It runs a simulated heater through
   the same protocol code.

| Area | What you get |
|---|---|
| Dashboard | A live cutaway of the heater driven by its own readings, room-temperature dial (drag the notch to set the target), start/stop, Thermostat / Fixed level mode, target or level control, run phase (standby → self-test → ignition → heating → cool-down), readings, fault banner with plain-language fault text. Scroll down for the **fuel tank**, the **soot** in the burner and more readings. Drag to turn the heater |
| History | Room and target, heat exchanger and supply voltage over 5 / 15 / 60 minutes |
| Settings | Every setting the heater reports: temperature and altitude units, language, pump type, sensor offset, auto start/stop, backlight, timers, clock sync. Unified **Tank size** (presets `5 L`–`50 L` + custom `0.5–200 L`, synced with the heater when supported), fuel types & soot reset. App settings: looks, Calm mode, fuel and soot tracking, PIN, Sunster Neo password, refresh rate, reconnect on launch, auto update check |
| Diagnostics | Live log of every Bluetooth frame sent and received, decoded facts, export to a text file in `Documents\Bluetooth Diesel Heater Control` |
| Info | App version, revision, build date, connected heater, integrated GitHub Releases updater (check, release notes, download progress, install), MIT licence, and third-party notices |

Changes you make show as *pending* until the heater confirms them. The app never
displays a value the heater hasn't reported.

### Programmes and safety
| Control | What it does |
|---|---|
| **Emergency stop** (red, sidebar) | Cuts the fuel at once: cancels every programme and queued command, sends stop and repeats it until the heater confirms. The heater's fan keeps running to cool it down. No heater offers a hard stop over Bluetooth, and cutting power while hot risks overheating. |
| **Turbo** | Full power (level 10) for 15, 30, 60 min, a custom duration (1–240 min), or until you change the setting, then back to your previous setting. |
| **Burn off soot** | Full power for 1 to 60 minutes (default 10) to clear carbon. Can also run automatically after each start and/or before each stop (Settings). |
| **Stop / shutdown sequence** | Burn-off (if enabled), then fuel off, then fan cool-down (with approximate progress), then standby. Pressing Stop again, or "Stop now", skips the burn-off. Your previous level or target is put back so the next start isn't at full power. |
| **Fan only** | Supported on `ABBA` and on the `AA` and `CBFF` boards known to have it; experimental opt-in in Settings ("Try fan-only on this heater") for other `AA` and `CBFF` boards. Not exposed over Bluetooth on HeatGenie / Boygu, Sunster Neo, Hcalory, or FDIK. |
| **Fuel pump priming** | Supported on HeatGenie / Boygu via a confirmed two-stage handshake (standby-only, fault-free safety gate with live countdown and Stop priming). |
| **Heating time, fuel left, weight, soot & time left** | Estimates from heat output while connected (0.16 to 0.52 L/h by level, adjustable), with 5 fuel types (Diesel, Red Diesel, Winter Diesel, Kerosene, HVO), live fuel weight (`kg`), custom tank size (`0.5–200 L`), and estimated soot buildup (`0–100 %`). Tap "Refilled" (optionally with litres added) to reset and self-calibrate. Low-fuel warning at 15 % by default. |

While a programme runs, the PC is kept awake. Disconnecting or closing the app during a timed **Turbo** or **Burn-off** keeps the timer running on wall-clock time and computes the exact remaining delta when you reconnect; untimed "Until changed" turbo and shutdown sequences still end safely on disconnect. On heaters without a Bluetooth priming command, use the heater's own panel.

### Looks
**Settings → Look** (or the button at the bottom of the sidebar) picks **System**, **Light**, **Dark** or **Black**, then a colour theme on top: Ember, Amber, Sunset, Forest, Ocean, Colourful, Slate, Graphite, High contrast, or your own colour. Panels are **Glass** or **Flat**. The picker shows the text contrast of the look you chose. New installs start with System, Slate and Glass, in Calm mode.

**Calm mode** swaps the live heater for the classic dial and a still drawing: nothing moves, and it uses the least power. PCs without WebGL 2 get it automatically.

**Track fuel and soot** (Settings → Fuel and run time) can be turned off. The tank then stays full and the burner clean, and nothing is estimated.

Start, Turbo, Burn-off, and Prime buttons use a 600 ms press-and-hold safety gesture when starting from off/standby, and exported diagnostics logs redact BLE MACs, PINs, and Neo passwords.

## Supported heater protocols
Compatible heaters use different Bluetooth protocols depending on their controller board.
The app supports and auto-detects all of them:

| Protocol | Phone app it replaces | Coverage |
|---|---|---|
| AirHeaterBLE AA55 / AA66 (plain + encrypted) | AirHeaterBLE | Full |
| Sunster V2.1 "CBFF" (MAC-keyed encryption) | Sunster | Full |
| Sunster Neo / DZ06 (HTB1, TB10 Pink) | Sunster Neo | Power, mode, target/level (with level-target °C info), cleaning phase, `0x5C` config info, room temp, voltage, altitude. Other readings aren't publicly documented yet; use Diagnostics → Export log to capture them |
| HeaterCC "ABBA" | AirHeaterCC | Full |
| Hcalory MVP1 / W1 ("0E04", service FFF0) | Hcalory | Full (readings, power, mode, level, target, auto start/stop, °C/°F unit) |
| Hcalory MVP2 (service BD39) | Hcalory | Full, as MVP1 plus PIN and clock. Built from public captures, not yet tried on a real heater |
| FDIK A5.0 | Parking Heater | Readings, faults, power, mode, level, target. Built from public captures, not yet tried on a real heater |
| HeatGenie / Boygu ("AA F2", service 181A) | HeatGenie | Full (readings, power, mode, level, target, °C/°F unit, clock sync, and fuel pump priming) |
| Webasto Cronus | ThermoConnect | **Recognised only:** the app says so and sends nothing. Export a diagnostics log so support can be added |

Protocol details and sources: [docs/protocol-research.md](docs/protocol-research.md).
Settings marked **Experimental** are documented by the community but not confirmed on every model.

## Troubleshooting
- **Can't connect:** close the phone app, check that the heater has power, and move the PC within a few metres.
- **Connected but "Heater not recognised":** check the PIN in Settings (factory 1234), then export the diagnostics log.
- **Sunster V2.1 heaters** encrypt with their Bluetooth address. If Windows reports a
  different address, enter the real one under Settings → Advanced.

## Building from source
```powershell
.\build.ps1                       # creates .venv if needed, runs tests, builds dist\BluetoothDieselHeaterControl.exe
.\build.ps1 -SkipTests
.\installer\build_installer.ps1   # packages dist\BluetoothDieselHeaterControl-<version>-win64-setup.exe
```
Development:
```powershell
.\.venv\Scripts\python.exe -m pytest            # protocol, controller and API tests
.\.venv\Scripts\python.exe main.py --demo        # app window with the demo heater
.\.venv\Scripts\python.exe main.py --dev 5173    # UI in a browser at http://127.0.0.1:5173
```
Settings are stored in `%APPDATA%\BluetoothDieselHeaterControl\settings.json`.

## Versions and releases
Changes are listed in [CHANGELOG.md](CHANGELOG.md) and follow semantic versioning. The version
lives in heater_app/__init__.py. Release builds also record the git revision and build date:
see the **Info** tab in the app, or the `.exe`'s Properties → Details. Builds are attached to the
GitHub release for each version tag (X.Y.Z).

## Licence
Copyright (C) 2026 3nz0fred.

This program is released under the MIT License; see [LICENSE](LICENSE).
