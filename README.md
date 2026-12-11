# Bluetooth Diesel Heater Control for Windows

> Independent, unofficial app. Not affiliated with, endorsed by or connected to Sunster or any heater manufacturer. Brand names are used only to describe compatibility.

A Windows desktop app that controls and monitors a diesel heater
(e.g. the 8 kW all-in-one) over Bluetooth LE.

- **Windows Installer:** `dist\BluetoothDieselHeaterControl-2.5.0-win64-setup.exe` (installs to `%LOCALAPPDATA%\Programs\BluetoothDieselHeaterControl` with Start Menu & Desktop shortcuts and Add/Remove Programs uninstaller)
- **Portable single-file `.exe`:** `dist\BluetoothDieselHeaterControl.exe`

<p align="center">
<img src="docs/screenshots/win-dashboard.png" alt="Windows Dashboard" width="760">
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
| Dashboard | Room-temperature dial (drag the notch to set the target, live procedural Flame/GlowPlug/SpinningFan & sparks), start/stop, Thermostat / Fixed level mode, target or level control, run phase (standby → self-test → ignition → heating → cool-down), top 3 primary readings + collapsible **More readings** drop-down panel, dedicated **Fuel estimate** card, fault banner with plain-language fault text |
| History | Room and target, heat exchanger and supply voltage over 5 / 15 / 60 minutes |
| Settings | Every setting the heater reports: temperature and altitude units, language, tank volume, pump type, sensor offset, auto start/stop, backlight, timers, clock sync. App settings: 9 themes (Glass Dark default), Neon presets/pickers, Calm visuals, PIN, Sunster Neo password, refresh rate, reconnect on launch, auto update check |
| Diagnostics | Live log of every Bluetooth frame sent and received, decoded facts, export to a text file in `Documents\Bluetooth Diesel Heater Control` |
| Info | App version, revision, build date, connected heater, integrated GitHub Releases updater (check, release notes, download progress, install), MIT licence, and third-party notices |

Changes you make show as *pending* until the heater confirms them. The app never
displays a value the heater hasn't reported.

### Programmes and safety
| Control | What it does |
|---|---|
| **Emergency stop** (red, sidebar) | Cuts the fuel at once: cancels every programme and queued command, sends stop and repeats it until the heater confirms. The heater's fan keeps running to cool it down. No heater offers a hard stop over Bluetooth, and cutting power while hot risks overheating. |
| **Turbo** | Full power (level 10) for 15, 30 or 60 minutes, or until you change the setting, then back to your previous setting. |
| **Burn off soot** | Full power for 1 to 30 minutes (default 10) to clear carbon. Can also run automatically after each start and/or before each stop (Settings). |
| **Stop / shutdown sequence** | Burn-off (if enabled), then fuel off, then fan cool-down (with approximate progress), then standby. Pressing Stop again, or "Stop now", skips the burn-off. Your previous level or target is put back so the next start isn't at full power. |
| **Fan only** | Supported on `ABBA`; experimental opt-in in Settings ("Try fan-only on this heater") for `AA` and `CBFF` boards. |
| **Fuel pump priming** | Supported on HeatGenie / Boygu (standby-only, fault-free safety gate with live countdown and Stop priming). |
| **Heating time, fuel left, time left** | Estimates from heat output while the app is connected (0.16 to 0.52 L/h by level, adjustable). Tap "Refilled" (optionally with litres added) to reset and self-calibrate. Low-fuel warning at 15 % by default. |

While a programme runs, the PC is kept awake. Disconnecting or closing the app ends a
programme safely: a shutdown sequence stops the heater, and turbo or burn-off returns it to
your previous setting. On heaters without a Bluetooth priming command, use the heater's own panel.

**Themes & Visuals:** Settings (and the bottom-left sidebar theme picker) offers **9 themes** — **System**, Dark editions (**Dark**, **Colourful**, **Neon**, **Glass Dark** [default]), and Light editions (**Light**, **Colourful Light**, **Neon Light**, **Glass Light**) — plus 5 Neon presets, custom glow/accent colour pickers, and a **Calm visuals** toggle to pause animations, prism/orb drifts, and scanlines. Start, Turbo, Burn-off, and Prime buttons use a 600 ms press-and-hold safety gesture when starting from off/standby, and exported diagnostics logs redact BLE MACs, PINs, and Neo passwords.

## Supported heater protocols
Compatible heaters use different Bluetooth protocols depending on their controller board.
The app supports and auto-detects all of them:

| Protocol | Phone app it replaces | Coverage |
|---|---|---|
| AirHeaterBLE AA55 / AA66 (plain + encrypted) | AirHeaterBLE | Full |
| Sunster V2.1 "CBFF" (MAC-keyed encryption) | Sunster | Full |
| Sunster Neo / DZ06 (HTB1, TB10 Pink) | Sunster Neo | Power, mode, target/level (with level-target °C info), cleaning phase, `0x5C` config info, room temp, voltage, altitude. Other readings aren't publicly documented yet; use Diagnostics → Export log to capture them |
| HeaterCC "ABBA" | AirHeaterCC | Full |
| Hcalory MVP1 / W1 ("0E04", service FFF0) | Hcalory | Full (readings, power, mode, level, target) |
| HeatGenie / Boygu ("AA F2", service 181A) | HeatGenie | Full (readings, power, mode, level, target, °C/°F unit, clock sync, and fuel pump priming) |
| Hcalory MVP2 (BD39), Webasto Cronus | Hcalory, ThermoConnect | **Recognised only:** the app says so and sends nothing. Export a diagnostics log so support can be added |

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
see Settings → About in the app, or the .exe's Properties → Details. Builds are attached to the
GitHub release for each version tag (X.Y.Z).

## Licence
Copyright (C) 2026 3nz0fred.

This program is released under the MIT License; see [LICENSE](LICENSE).
