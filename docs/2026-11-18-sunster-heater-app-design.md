# Bluetooth Diesel Heater Control — Windows app design (approved 2026-11-18)

## Intent
Control and monitor an 8 kW all-in-one diesel heater from a Windows PC over
Bluetooth LE, as a single `BluetoothDieselHeaterControl.exe`. Modern, tidy UI with dark and light
themes, real-time temperature monitoring and a power toggle, exposing every feature,
mode, setting and reading the heater provides over BLE.

## Goals
- Scan, connect, auto-detect protocol, auto-reconnect.
- Power on/off; mode (Level 1–10 / Thermostat 8–36 °C / Ventilation where supported);
  set level / target temperature.
- Live readings: cabin temp, heat-exchanger (case) temp, supply voltage, altitude,
  run phase, error code with plain-language meaning, CO ppm, remaining run time, etc.
  — whatever the detected protocol reports.
- Live history chart (cabin / case / target temp, voltage).
- Heater settings the protocol supports: temperature unit, altitude unit, language,
  tank volume, pump type, temperature offset, auto start/stop, backlight, clock sync,
  timer, PIN.
- App settings: theme (system/dark/light), PIN, MAC override, auto-connect, poll rate.
- Demo mode: simulated heater that speaks a real protocol through the same parser.
- Diagnostics: raw TX/RX frame log with decoded view and export (to map undocumented
  fields, especially on Sunster Neo units).

## Non-goals
- macOS/Linux, phone app, cloud/remote access, firmware updates.
- Hcalory protocol (not used by Sunster).

## Anti-goals
- UI showing optimistic state: controls reflect what the heater *reports*.
- Silently sending commands the protocol research marks unconfirmed without labelling
  them "experimental" in the UI.

## Constraints
- PC: Windows 11, Python 3.10, Intel BLE radio, WebView2 present, no .NET SDK.
- Heater accepts one BLE connection at a time (phone app must be disconnected).
- Which Sunster protocol the user's unit speaks is unknown ("Not sure") → auto-detect.

## Approaches
| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Python + bleak (WinRT BLE) + pywebview/WebView2 HTML UI, PyInstaller one-file exe | No system installs; best UI polish per effort; protocol logic mirrors the tested Python reference implementations |
| B | C#/WPF + WinRT BLE | Native, but needs .NET 8 SDK (~1 GB) and far more UI code for the same look |
| C | Python + PySide6/Qt | ~3× larger exe; custom-painted gauges/charts cost more effort |

User picked A.

## Protocol families supported (see `protocol-research.md`)
1. AA55 / AA66, plain and XOR-"password" encrypted (AirHeaterBLE) — FFE0/FFE1.
2. CBFF / FEAA "Sunster V2.1" — FFE0/FFE1 (fallback FFF0), XOR with
   `passwordA2409PW` and the MAC; PIN handshake; 47-byte status.
3. Sunster Neo / DZ06 — FFF0, write FFF1, notify FFF2, CRC16/MODBUS framing,
   handshake, partial status map.
4. ABBA (HeaterCC) — FFF0, write FFF2, notify FFF1.

Detection: by GATT layout, then by the header of the first notification.

## Architecture
```
heater_app/
  protocols/   base.py (HeaterState, Capabilities, Protocol ABC), aa55.py, cbff.py,
               neo.py, abba.py, detect.py, errors.py — pure, unit-tested
  transport.py BLE (bleak) in a background asyncio thread: scan, connect, notify,
               write, auto-reconnect, poll loop
  simulator.py Fake transport implementing heater thermals; speaks AA55-encrypted
  controller.py Owns transport+protocol, history ring buffer, frame log, command queue
  api.py       JS bridge (pywebview js_api); dev HTTP bridge for browser preview
  config.py    %APPDATA%\BluetoothDieselHeaterControl\settings.json
  web/         index.html, styles.css, app.js (no external CDN; works offline)
main.py        entry point; --dev-server serves the UI over HTTP for previews
tests/         pytest vectors from the research
build.ps1      venv + PyInstaller one-file build → dist\BluetoothDieselHeaterControl.exe
```
UI → Python: `api.call(...)`. Python → UI: UI polls `get_snapshot(since_seq)` ~4×/s.

## Left to the builder
Visual design details, icon, chart rendering, exact layout.
