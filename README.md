# Bluetooth Diesel Heater Control for Windows

[![Latest Release](https://img.shields.io/github/v/release/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows?label=Download&color=38bdf8)](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D6)](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Android Companion](https://img.shields.io/badge/Android-Companion%20App-3DDC84)](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control)

A free, open-source **Windows 10 and 11 app that controls Chinese diesel heaters over Bluetooth**. It works with 2 kW, 5 kW and 8 kW parking heaters that use the **Vevor, Sunster, AirHeaterBLE, Hcalory, HeatGenie, Boygu, Mudiro, HeaterCC / AirHeaterCC or FDIK** boards and apps, and takes the place of the maker's phone app. Made for campervans, motorhomes, boats, garages and workshops.

**[Download for Windows](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest)** · [Supported heaters](#supported-heaters) · [What's new](CHANGELOG.md) · [Android app](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control)

## Screenshots
The pictures show the built-in demo heater, which has the features of every supported make. Your own heater may show fewer.

**Calm mode**, the look a new install starts with: the classic dial and a still drawing, using the least power.

<p align="center">
<img src="docs/screenshots/windows-calm-mode.webp" alt="Calm mode in the Windows diesel heater app: temperature dial, heat output level 7 and a still drawing of the heater" width="820">
</p>

**Standard mode:** a live 3D cutaway of the heater, driven by its own readings, with everything it reports beside the controls.

<p align="center">
<img src="docs/screenshots/windows-standard-mode.webp" alt="Standard mode: live 3D cutaway of a diesel heater burning at level 7, with temperature, voltage, fuel and controls" width="820">
</p>

**Themes:** pick light, dark or black, a colour, and glass or flat panels.

<p align="center">
<img src="docs/screenshots/windows-theme-picker.webp" alt="Theme picker in Settings with nine colour themes, custom colour, glass or flat panels and the Calm mode switch" width="49%">
<img src="docs/screenshots/windows-theme-light-ocean.webp" alt="Ocean theme in light mode" width="49%">
</p>

<p align="center">
<img src="docs/screenshots/windows-theme-black-forest.webp" alt="Forest theme in black mode" width="49%">
<img src="docs/screenshots/windows-theme-colourful.webp" alt="Colourful theme in dark mode" width="49%">
</p>

**Heater timers:** the start times stored in the heater itself, which run with the app closed.

<p align="center">
<img src="docs/screenshots/windows-timers.webp" alt="Heater timers in Settings: start and stop times, thermostat or fixed level, and the days of the week" width="820">
</p>

**Fuel and soot:** what is left in the tank, the hours left at each level, and an estimate of soot in the burner.

<p align="center">
<img src="docs/screenshots/windows-fuel-tank.webp" alt="Fuel tank view: litres left and hours left at each heat level" width="49%">
<img src="docs/screenshots/windows-soot.webp" alt="Soot view: inside the burner, with the soot build-up estimate" width="49%">
</p>

## Features
- **Start, stop, thermostat or fixed level**, with the run phase shown from self-test to cool-down
- **Every reading your heater sends, on the main screen:** room and exchanger temperature, voltage, altitude, CO, fan speed, fuel pump and more, with history graphs
- **Fault codes in plain language**, matched to your heater's own list
- **Emergency stop**, **Turbo** and **Burn off soot**, with timers and an automatic return to your previous setting
- **Fuel left, time left and soot** estimates for five fuel types
- **Heater timers:** set the start times stored in the heater itself, so it warms up with the app closed
- **Clock sync:** the heater's clock is set when you connect and every hour (you can turn this off)
- **Units and clock:** metric, imperial or US, and 12-hour or 24-hour times, for everything the app shows
- **Heater settings:** units, language, pump type, sensor offset and more, where the heater supports them
- **Nine colour themes** plus your own colour, in light, dark or black, with a power-saving **Calm mode**
- **Diagnostics:** a live log of every Bluetooth message, which you can export, and a **Support report** to share that leaves out names, addresses, serial numbers and PINs
- **Works offline:** no account, no cloud, no ads. The app goes online only to check for updates
- **Demo heater** built in, with the features of every supported make, so you can try everything without one. Your own heater may show fewer

## Download and install
You need Windows 10 or 11 and Bluetooth 4.0 or newer (Bluetooth LE). Get either file from the [latest release](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/latest):

- **Installer:** `BluetoothDieselHeaterControl-3.3.1-win64-setup.exe` installs to `%LOCALAPPDATA%\Programs\BluetoothDieselHeaterControl`, with Start menu and desktop shortcuts and an uninstaller
- **Portable:** `BluetoothDieselHeaterControl-3.3.1-win64.exe` is a single file that runs without installing

## Using it
1. **Close the phone app** (or turn off the phone's Bluetooth). The heater accepts
   only one Bluetooth connection at a time.
2. Start `BluetoothDieselHeaterControl.exe`, click **Find heaters**, pick your heater.
   The app identifies the heater's protocol automatically and remembers it for next time.
3. No heater nearby? Click **Try the demo heater**. It runs a simulated heater through
   the same protocol code.

| Area | What you get |
|---|---|
| Dashboard | A live cutaway of the heater driven by its own readings (a part the heater says nothing about is marked "Not reported"), room-temperature dial (drag the notch to set the target), start/stop, Thermostat / Fixed level mode, target or level control, run phase (standby → self-test → ignition → heating → cool-down), readings, fault banner with plain-language fault text. Scroll down for the **fuel tank**, the **soot** in the burner and the last 15 minutes. Drag to turn the heater |
| History | Room and target, heat exchanger and supply voltage over 5 / 15 / 60 minutes |
| Settings | Every setting the heater reports: temperature and altitude units, language, pump type, sensor offset, auto start/stop, backlight, clock sync. The heater's own **weekly timers**. Fuel added, **tank size** (the heater's own sizes, or any from `0.5` to `200 L`) and fuel type. Appearance, units, 12- or 24-hour clock, reconnect on launch, clock sync and alerts. **Advanced:** PIN, Sunster Neo password, address, refresh rate and fuel use |
| Diagnostics | Live log of every Bluetooth frame sent and received, decoded facts, export to a text file in `Documents\Bluetooth Diesel Heater Control`. Untick **Keep a log** to record nothing |
| Info | App version, revision, build date, connected heater, integrated GitHub Releases updater (check, release notes, download progress, install, automatic check), MIT licence, and third-party notices |

Changes you make show as *pending* until the heater confirms them. The app never
displays a value the heater hasn't reported.

### Programmes and safety
| Control | What it does |
|---|---|
| **Emergency stop** (red, sidebar) | Cuts the fuel at once: cancels every programme and queued command, sends stop and repeats it until the heater confirms. The heater's fan keeps running to cool it down. No heater offers a hard stop over Bluetooth, and cutting power while hot risks overheating. |
| **Turbo** | Full power (your heater's highest level) for 15, 30, 60 min, a custom duration (1–240 min), or until you change the setting, then back to your previous setting. |
| **Burn off soot** | Full power for 1 to 60 minutes (default 10) to clear carbon. Can also run automatically after each start and/or before each stop (Settings). |
| **Stop / shutdown sequence** | Burn-off (if enabled), then fuel off, then fan cool-down (with approximate progress), then standby. Pressing Stop again, or "Stop now", skips the burn-off. Your previous level or target is put back so the next start isn't at full power. |
| **Fan only** | Supported on HeaterCC, HeatGenie / Boygu, Sunster Neo and Hcalory, and on the `AA` and `CBFF` boards known to have it; experimental opt-in in Settings ("Try fan-only on this heater") for other `AA` and `CBFF` boards. Not available on FDIK. |
| **Clean-out** | Sunster Neo and the Hcalory models that have it: the heater's own clean-out programme. Starts only while the heater is off and has cooled down. |
| **Auto start/stop** | HeatGenie boards that have it: the heater stops when the room is warm and lights by itself when it cools. Elsewhere it is a switch in the heater's settings. |
| **Heater timers** | Sunster V2.1, HeaterCC, HeatGenie, Sunster Neo and Hcalory: the start times stored in the heater itself. They run even with the app closed. Nothing is sent until you save. AirHeaterBLE heaters hold one timer that repeats every day; give it a run time, because some never start without one. A Neo heater can't report its timers, so the app shows the ones it sent. |
| **Fuel pump priming** | Supported on HeatGenie / Boygu via a confirmed two-stage handshake (standby only, with a live countdown and Stop priming). Any fault other than a flame-out or failed ignition must be cleared first. |
| **Heating time, fuel left, weight, soot & time left** | Estimates while connected, from the pump's own speed where the heater sends it, otherwise from heat output (0.13 to 0.40 L/h by level, adjustable), with 5 fuel types (Diesel, Red Diesel, Winter Diesel, Kerosene, HVO), live fuel weight (`kg`), custom tank size (`0.5–200 L`), and estimated soot buildup (`0–100 %`). **Add fuel** has two buttons: "Filled to the top" (the amount is optional and calibrates the estimate) and "Added this much". Low-fuel warning at 15 % by default. |

While a programme runs, the PC is kept awake. Disconnecting or closing the app during a timed **Turbo** or **Burn-off** keeps the timer running on wall-clock time and computes the exact remaining delta when you reconnect; untimed "Until changed" turbo and shutdown sequences still end safely on disconnect. On heaters without a Bluetooth priming command, use the heater's own panel.

### Looks
**Settings → Look** (or the button at the bottom of the sidebar) picks **System**, **Light**, **Dark** or **Black**, then a colour theme on top: Ember, Amber, Sunset, Forest, Ocean, Colourful, Slate, Graphite, High contrast, or your own colour. Panels are **Glass** or **Flat**. The picker shows the text contrast of the look you chose. New installs start with System, Slate and Glass, in Calm mode.

**Calm mode** swaps the live heater for the classic dial and a still drawing: nothing moves, and it uses the least power. PCs without WebGL 2 get it automatically.

**Track fuel and soot** (Settings → Fuel and run time) can be turned off. The tank then stays full and the burner clean, and nothing is estimated. While it is on, the fuel and soot labels on the heater picture each have their own switch under Appearance. Soot is a rough guide: no heater measures it.

Start, Turbo, Burn-off, and Prime buttons use a 600 ms press-and-hold safety gesture when starting from off/standby, and exported diagnostics logs hide PINs, Neo passwords and half of the Bluetooth address.

## Supported heaters
Diesel heaters sold under many brands use different Bluetooth protocols, depending on their controller board.
The app works out which one yours uses when it connects.

The app shows only what the connected heater supports, so the controls and settings differ from one heater to the next.

| Protocol | Phone app it replaces | What works |
|---|---|---|
| AirHeaterBLE AA55 / AA66 (plain and encrypted) | AirHeaterBLE | Everything the heater reports, and the settings it reports. Older unencrypted heaters report no settings: power, mode, level, target and PIN only. One timer that repeats daily, clock sync, and an estimated running clock for boards that only report when theirs was set. Boards with 4 or 5 levels show the right number. **Fan only** and **Boost** (Max Heat) appear on boards that have them |
| Sunster V2.1 "CBFF" (encrypted) | Sunster, AirHeaterBLE | Everything the heater reports, and the settings it reports. PIN change, factory reset, timers, clock sync, CO, remaining run time. **Fan only** and **Boost** appear on boards that have them, and only your heater's own languages are listed |
| Sunster Neo / DZ06 (HTB1, TB10 Pink) | Sunster Neo | Power, thermostat, level, fan only, clean-out, weekly timers. Units, voice, max heat, auto start/stop, tank and pump size, installer settings. Voltage (12 V and 24 V), altitude, exchanger temperature, fan and pump speed, fuel level, run time, serial number |
| HeaterCC "ABBA" | AirHeaterCC | Power, thermostat, level, fan only, weekly timers, clock sync. Units, auto start/stop with its restart and stop limits, high-altitude mode. Voltage, altitude, faults |
| HeatGenie / Boygu (service 181A) | HeatGenie | Power, thermostat, level, fan only, weekly timers, clock sync, °C/°F, **fuel pump priming**, and auto start/stop on boards that have it. Fan speed, pump, glow plug, intake and outlet readings, firmware, rated power, and altitude where a sensor is fitted |
| Hcalory MVP1 / W1 (service FFF0) | Hcalory | Power, thermostat, level 1 to 6, fan only, timers, auto start/stop, units, high-altitude mode. Voltage, faults |
| Hcalory MVP1.2 and 1.3 (service FFF0) | Hcalory | As MVP1, with a PIN and level 1 to 10 |
| Hcalory MVP2 (service BD39) | Hcalory | As MVP1, plus PIN, clock, scenes, fan speed, clean-out where the model has it, level 1 to 10, timers by weekday, CO reading and limit, fuel used, firmware |
| FDIK A5.0 | Parking Heater | Power, thermostat, level 1 to 6, fuel pump button. Room temperature, voltage, faults |
| Webasto Cronus | ThermoConnect | **Readings only.** Temperature, voltage, target, level and run time, where the heater reports them. This app can't start or stop these heaters |

Support is built from public captures and the makers' own apps. Tell us how yours does,
working or not, with the [heater report form](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/issues/new?template=heater-report.yml).

HeaterCC, Hcalory MVP1 and FDIK heaters only have up and down steps for the level (Hcalory MVP1 and FDIK for the target too). The app
sends one step at a time and waits for the heater to show it, so a big change takes a few seconds.

Protocol details and sources: [docs/protocol-research.md](docs/protocol-research.md).

Settings marked **Experimental** are documented by the community but not confirmed on every model.

## Troubleshooting
- **Can't connect:** close the phone app, check that the heater has power, and move the PC within a few metres.
- **Connected but "Heater not recognised":** check the PIN in Settings (factory 1234), then make a **Support report** in Diagnostics or export the log.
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
Copyright (C) 2026 3nz0fred. Not affiliated with any heater manufacturer. Brand names are used only to describe compatibility.

This program is released under the MIT License; see [LICENSE](LICENSE).
