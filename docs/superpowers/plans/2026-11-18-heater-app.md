# Bluetooth Diesel Heater Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A single-file Windows `BluetoothDieselHeaterControl.exe` that controls and monitors a diesel heater over BLE with a modern dark/light UI.

**Architecture:** Pure-Python protocol codecs (one module per heater family) behind a `Protocol` interface; a `HeaterController` runs bleak (or a simulator) on a background asyncio thread and keeps state/history/log; a pywebview (WebView2) window renders an HTML/CSS/JS UI that calls a small `Api` bridge and polls `get_snapshot`.

**Tech Stack:** Python 3.10, bleak 3.1.0, pywebview 6.2.1, PyInstaller 6.22.3, pytest, Pillow (icon only). No CDN assets.

**Spec:** `docs/2026-11-18-sunster-heater-app-design.md`; byte-level reference `docs/protocol-research.md`.

## Global Constraints
- Python 3.10 compatible syntax (no `match` on 3.11-only features, no `Self`, no `TaskGroup`).
- All deps from the project `.venv`; run tools as `.\.venv\Scripts\python.exe -m ...`.
- UI works offline: no external fonts/scripts/CDNs.
- UI shows only heater-reported state; controls disabled while disconnected.
- Commands marked UNCONFIRMED in the research are labelled "experimental" in the UI.
- Default PIN 1234; Neo default password 100000000; settings file `%APPDATA%\BluetoothDieselHeaterControl\settings.json`.
- Temperatures stored in °C internally; level range 1–10; target range 8–36 °C unless the heater reports another range.

## Review Focus
1. Heater drops out of range mid-session → snapshot shows `link: "reconnecting"`, controls disabled, auto-reconnect; no exception escapes. (Task 5 `test_disconnect_triggers_reconnecting`)
2. Garbage / unmapped notification bytes (likely on Neo units) → logged, ignored, no crash. (Tasks 1–3 `test_parse_garbage_returns_false`)
3. Bluetooth radio off or bleak error on scan/connect → readable `error` in snapshot. (Task 5 `test_scan_error_surfaces_message`)
4. Out-of-range user input (level 11, target 50 °C) → clamped to the heater's range. (Task 1 `test_clamps_out_of_range`)
5. Phone app still holding the connection → connect times out with a message telling the user to close the phone app. (Task 5 `test_connect_failure_message`)

---

### Task 1: Protocol core + AA55/AA66 family
**Files:** Create `heater_app/__init__.py`, `heater_app/protocols/__init__.py`, `heater_app/protocols/base.py`, `heater_app/protocols/errors.py`, `heater_app/protocols/aa.py`; Test `tests/test_aa.py`

**Interfaces — Produces:**
- `base.HeaterState` dataclass (all optional, default None): `power_on: bool`, `phase: str` (one of `off, standby, self_test, ignition, running, cooldown, ventilation, shutting_down, fault, unknown`), `phase_raw: int`, `mode: str` (`level|temperature|ventilation|boost|manual`), `set_level: int`, `set_temp: float` (°C), `gear: int`, `cabin_temp: float`, `case_temp: float`, `voltage: float`, `altitude: int`, `altitude_unit: str` (`m|ft`), `temp_unit: str` (`C|F`), `error_code: int`, `error_text: str`, `co_ppm: float`, `remaining_min: int`, `settings: dict[str,int]`, `info: dict[str,str]`; method `to_dict() -> dict`.
- `base.SettingSpec(key, label, kind: "choice"|"int"|"bool"|"action", options: list[tuple[int,str]]|None, min: int|None, max: int|None, experimental: bool=False)`.
- `base.Capabilities(modes: list[str], level_range=(1,10), temp_range=(8,36), absolute_level=True, settings: list[SettingSpec])`; `to_dict()`.
- `base.Protocol` ABC: attrs `family: str`, `service_uuid`, `write_uuid`, `notify_uuid`, `state: HeaterState`; methods `handshake() -> list[bytes]`, `status_request() -> bytes`, `parse(frame: bytes) -> bool` (True when a status frame updated `state`), `cmd_power(on) -> list[bytes]`, `cmd_mode(mode) -> list[bytes]`, `cmd_level(n) -> list[bytes]`, `cmd_temp(c: float) -> list[bytes]`, `cmd_setting(key, value: int) -> list[bytes]`, `capabilities() -> Capabilities`. Helpers `clamp(v, lo, hi)`, `uuid16(x: int) -> str`.
- `errors.describe(table: str, code: int) -> str` with tables `AA55`, `AA66`, `TWX`, `TY`, `XMZ`, `JW`, `ABBA` (texts from research).
- `aa.AAProtocol(pin=1234)`; `aa.xor_password(data: bytes) -> bytes`; `aa.build(cmd, arg, pin) -> bytes`. `family` becomes `AA55`, `AA55-enc`, `AA66` or `AA66-enc` after the first parsed frame.

- [ ] **Step 1: Write failing tests** — `test_command_vectors` (all 7 vectors from research §1, PIN 1234), `test_parse_aa55_plain` (sample → power_on True, error 3, phase running, altitude 1000, mode level, set_level 8, voltage 12.6, case 200, cabin 25), `test_parse_aa66_plain` (error read from byte 17), `test_encrypted_roundtrip` (xor_password(build plain 48-byte AA66 frame) parses with family `AA66-enc`, cabin = BE/10, CO ppm, settings `language/temp_unit/tank_volume/pump_type/altitude_unit/auto_start_stop/temp_offset/backlight`), `test_clamps_out_of_range` (`cmd_level(11)` → arg 10, `cmd_temp(50)` → arg 36), `test_parse_garbage_returns_false` (`b""`, `b"\x00"*5`, random 30 bytes → False, no raise).
- [ ] **Step 2: Run** `.\.venv\Scripts\python.exe -m pytest tests/test_aa.py -q` → FAIL (import error).
- [ ] **Step 3: Implement** per research §1. Settings exposed: language, temp_unit, tank_volume, pump_type, altitude_unit, temp_offset (−9..9), auto_start_stop (enc only), backlight, timer_* (experimental), `sync_clock` action (cmd 10).
- [ ] **Step 4: Run** tests → PASS.

### Task 2: CBFF / FEAA (Sunster V2.1)
**Files:** Create `heater_app/protocols/cbff.py`; Test `tests/test_cbff.py`
**Interfaces — Consumes:** Task 1 base. **Produces:** `cbff.CBFFProtocol(pin=1234, mac: str|None)`; `cbff.crypt(data: bytes, mac: str) -> bytes` (symmetric); `cbff.build_feaa(cmd1, cmd2, payload: bytes) -> bytes`; `cbff.normalize_mac(s) -> str` (uppercase hex, no separators).
- [ ] **Step 1: Failing tests** — `test_crypt_vectors` (both research vectors with MAC `DC32623528D3`), `test_handshake_and_power_frames` (decrypted vectors §2), `test_parse_captured_status` (captured frame → cabin 19, altitude 330, altitude_unit ft, voltage 12.7, power_on False, settings backlight 10), `test_settings_write_skips_255` (after parsing a frame with language=255, `cmd_setting("tank_volume", 3)` payload keeps index 5 = 255 untouched, index 6 = 3), `test_locked_beacon_triggers_handshake` (`parse(AA 77 + 8 bytes)` returns False and `pending_handshake` True), `test_parse_garbage_returns_false`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** per research §2 (fault family byte16 ≥128 selects table TY/XMZ/JW; else code in byte 16; mb). Encrypt outgoing frames when `mac` set. Power cmds reuse last `run_mode/run_param` (default 1, 5). **Step 4: Run** → PASS.

### Task 3: Sunster Neo (DZ06) + ABBA
**Files:** Create `heater_app/protocols/neo.py`, `heater_app/protocols/abba.py`; Test `tests/test_neo.py`, `tests/test_abba.py`
**Produces:** `neo.crc16_modbus(data) -> int`; `neo.NeoProtocol(password=100000000, now: Callable[[], int])` (`handshake()` returns the 3 startup frames); `abba.ABBAProtocol()`.
- [ ] **Step 1: Failing tests** — Neo: `test_control_vectors` (4 vectors §3), `test_startup_frame_layout` (first handshake frame = `29 0D 5C 00` + ts BE + `05F5E100` + `01` + CRC BE, fixed `now`), `test_parse_5a25` (synthetic 39 B: b3=5, b6=126, b15=22, b32-33=0x05DC, b34=2, b35=19 → running, 12.6 V, set_temp 22, altitude 1500, mode temperature, cabin 19), `test_target_range_from_5c16`. ABBA: `test_status_request` = `baab04cc00000035`, `test_parse_samples` (first → heating, level mode, level 7, 12 V, cabin 16, case 700, altitude 1234; second → mode byte FF so error_code = b6 = 42, phase standby), `test_level_steps` (state level 3, `cmd_level(5)` → two `A2` frames). Both: `test_parse_garbage_returns_false`.
- [ ] **Step 2–4:** run → FAIL, implement per research §3–4, run → PASS.

### Task 4: Family detection
**Files:** Create `heater_app/protocols/detect.py`; Test `tests/test_detect.py`
**Produces:** `detect.families_for_gatt(chars: dict[str, set[str]]) -> list[str]` (map char uuid → property set incl. `notify`, `write`, `write-without-response`; returns ordered candidates from `AA`, `CBFF`, `NEO`, `ABBA`); `detect.classify(frame: bytes, mac: str|None) -> str|None` (`AA`, `CBFF`, `CBFF-locked`, `NEO`, `ABBA`); `detect.make(family, cfg: dict, mac) -> Protocol`; `detect.probe_frames(family, cfg, mac) -> list[bytes]`.
- [ ] Steps: failing tests (`test_classify_each_sample` using every sample in the research, `test_gatt_layouts`), implement, pass.

### Task 5: Simulator, transport, controller
**Files:** Create `heater_app/simulator.py`, `heater_app/transport.py`, `heater_app/controller.py`; Test `tests/test_simulator.py`, `tests/test_controller.py`
**Produces:**
- `transport.BleTransport` async: `scan(timeout) -> list[dict(address,name,rssi,heater_hint)]`, `connect(address, on_frame, on_disconnect) -> dict(chars)`, `start_notify(uuid)`, `write(uuid, data)`, `disconnect()`, `mac` property.
- `simulator.SimTransport` same surface; models an AA66-enc heater: self-test 4 s → ignition 15 s → running → cooldown 25 s → standby; `time_scale` param for tests.
- `controller.HeaterController(config: dict, transport_factory=None)`: `scan()`, `connect(address)`, `start_demo()`, `disconnect()`, `power(on)`, `set_mode(m)`, `set_level(n)`, `set_temp(c)`, `set_setting(k, v)`, `snapshot(since: int) -> dict` with keys `link` (`idle|scanning|connecting|detecting|connected|reconnecting|demo`), `device`, `family`, `state`, `caps`, `history` (points `{t, cabin, case, target, voltage}` newer than `since`), `log` (`{seq, t, dir: tx|rx|info|error, hex, note}`), `devices`, `error`, `seq`; `shutdown()`.
- [ ] **Step 1: Failing tests** — `test_sim_power_cycle` (time_scale 100: power on → running → cabin rises; power off → cooldown → standby), `test_demo_end_to_end` (controller demo: `power(True)` reaches `running` in snapshot; `set_temp(25)` reflected in `state.set_temp`), `test_disconnect_triggers_reconnecting`, `test_scan_error_surfaces_message`, `test_connect_failure_message` (fake transport raising `TimeoutError` → error mentions closing the phone app).
- [ ] **Step 2–4:** run → FAIL, implement (single asyncio loop thread; poll every `poll_interval_s`; reconnect with backoff 2→15 s; history ring 3600 points; log ring 2000), run → PASS.

### Task 6: Config, Api bridge, entry point
**Files:** Create `heater_app/config.py`, `heater_app/api.py`, `main.py`; Test `tests/test_api.py`
**Produces:** `config.load() -> dict`, `config.save(d)`; `api.Api(controller)` methods (JSON-safe): `get_snapshot(since)`, `scan()`, `connect(address)`, `start_demo()`, `disconnect()`, `power(on)`, `set_mode(m)`, `set_level(n)`, `set_temp(c)`, `set_setting(k,v)`, `get_config()`, `set_config(patch)`, `export_log() -> str path`, `clear_log()`. `main.py`: default opens pywebview window (1180×780, min 900×640, title "Bluetooth Diesel Heater Control"); `--dev [port]` serves `heater_app/web` + `POST /api/<method>` JSON bridge on 127.0.0.1 for browser preview; closes BLE on exit.
- [ ] Steps: failing `test_api_roundtrip_demo` (Api over demo controller returns JSON-serialisable snapshot), implement, pass.

### Task 7: Web UI
**Files:** Create `heater_app/web/index.html`, `heater_app/web/styles.css`, `heater_app/web/app.js`
Views: Dashboard (gauge ring cabin temp + target, power button, phase tracker, mode segmented control, level/target stepper, stat tiles, error banner), History (canvas chart, 5/15/60 min), Settings (heater settings from `caps.settings`, app settings: theme, PIN, MAC override, Neo password, auto-connect, poll interval), Diagnostics (log table, export/clear), Connect sheet (scan list with RSSI, demo button). Theme tokens in CSS variables; `data-theme` on `<html>`.
- [ ] Verify via `python main.py --dev 8765` in the browser pane: demo connect, power on, mode switch, dark + light screenshots, mobile-narrow width has no overflow.

### Task 8: Icon + build (cheaper worker)
**Files:** Create `tools/make_icon.py`, `build.ps1`; output `dist\BluetoothDieselHeaterControl.exe`
- [ ] `make_icon.py` draws a flame-in-rounded-square icon with Pillow → `assets/icon.ico` (16–256 px).
- [ ] `build.ps1`: runs tests, icon, then `pyinstaller --noconfirm --onefile --windowed --name BluetoothDieselHeaterControl --icon assets/icon.ico --add-data "heater_app/web;heater_app/web" --collect-all webview --collect-all bleak --collect-submodules winrt main.py`.
- [ ] Verify: exe launches, window title "Bluetooth Diesel Heater Control" present after 8 s (`Get-Process BluetoothDieselHeaterControl | % MainWindowTitle`), demo works.

### Task 9: Final verification
- [ ] Full pytest run green; exe smoke test; real BLE scan from the exe lists nearby devices (heater test needs the user).
