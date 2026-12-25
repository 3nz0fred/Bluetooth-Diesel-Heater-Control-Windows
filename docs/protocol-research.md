# Diesel heater BLE protocols — reference (updated v3.2.0)

Sources (abbrev.):
- [SP-lib] https://github.com/Spettacolo83/diesel-heater-ble (protocol.py, const.py, tests/test_protocol.py)
- [SP-HA] https://github.com/Spettacolo83/homeassistant-diesel-heater (docs/protocols/*.md, coordinator.py, tests/)
- [WH] https://github.com/warehog/esphome-diesel-heater-ble
- [BD] https://github.com/bderleta/vevor-ble-bridge
- [ZEN] https://github.com/zenfortv/diesel-heater-ble
- [BOO] https://github.com/Bakterium/Nordkapp-Booyood-Controlled-Diesel-Heater-BLE
- PR #172 fault tables: https://github.com/Wheemer/homeassistant-diesel-heater/blob/fix/protocol-fault-mappings/custom_components/diesel_heater/faults.py

UUIDs expand to `0000XXXX-0000-1000-8000-00805f9b34fb`. The heater accepts ONE BLE
connection at a time — close the phone app first.

## Which protocol does a Sunster speak?
Depends on display/board:
| Display / board | Protocol |
|---|---|
| S-A2409PRO WiFi+BT LCD (Sunster app) | CBFF V2.1 encrypted (FEAA) |
| S-A2200B display | AA66 encrypted |
| TB10Pro WiFi | CBFF |
| S-DZ06 switch + A322 board (HTB1 8 kW, TB10 Pink; Sunster Neo app) | Neo/DZ06 (split FFF0, CRC16) |
| older LCD units (AirHeaterBLE app) | AA55/AA66 |

## Detection (from [SP-HA] coordinator.py)
1. Services: BD39 → Hcalory MVP2. 181A (with AA..F2 status) → HeatGenie / Boygu.
   FFF0 with FFF1 notify + FFF2 write → ABBA (`AB BA`) or Hcalory MVP1 (`00 01` / `00 02` / `00 03`)
   or FDIK A5.0 (`AA 55 BD`, 7 B).
   FFF0 with FFF1 write + FFF2 notify → Neo. FFE0/FFE1 → AA55/AA66/CBFF.
2. Subscribe, send the family query, classify the reply header:
   `AA 55` 18/20 B → AA55 · `AA 66` 20 B → AA66 · 48 B → XOR "password" then AA55/AA66 ·
   `AB BA` → ABBA · `CB FF` or decryptable `FE AA` → CBFF · `AA 77` 10 B → CBFF locked
   (send PIN handshake) · `5A 25` → Neo.
3. CBFF encrypted replies have no stable header: try plain, then decrypt with MAC key,
   validate FEAA length + checksum.

---
## 1. AA55 / AA66 (AirHeaterBLE) — FFE0 / FFE1 (write+notify same char)

### Command (always 8 bytes, plain even for encrypted-status heaters)
```
AA 55 PIN_HI PIN_LO CMD ARG_LO ARG_HI CHK
PIN_HI = pin // 100, PIN_LO = pin % 100 (1234 → 0C 22)
CHK = (b2+b3+b4+b5+b6) & 0xFF
```
Command codes (DECIMAL):
| Cmd | Meaning | Arg |
|---|---|---|
| 1 | status request | 0 |
| 2 | running mode | 1 level, 2 temperature (3 ventilation on some AA66) |
| 3 | power | 1 on, 0 off |
| 4 | level 1–10 or target temp 8–36 (46–97 in °F) depending on mode | value |
| 10 | set clock | 60*h + m |
| 11 | timer start, every day | minutes since midnight. The maker always sends 12 straight after |
| 12 | timer run time | minutes, 0-600 in steps of 30. The maker sends 0 for "Max", but it depends on the controller: one (part 11220003) is reported to start and keep running with 0, another (part 0) does not start at all |
| 13 | timer on/off | 0/1. The maker sets the clock (10) on opening its timer page |
| 14 | language | 0 EN, 1 CN, 2 RU, 3 Silent, 4 DE, 5 TR, 6 KO |
| 15 | temp unit | 0 °C, 1 °F |
| 16 | tank volume | index 0–10; **20/21 = Bluetooth off/on, never send 20** (it cuts the app off) |
| 17 | pump type / RF433 | 0–3 = 16/22/28/32 µl; 20/21 = RF433 off/on |
| 18 | auto start/stop (encrypted variants) | 0/1 |
| 19 | altitude unit | 0 m, 1 ft |
| 20 | temp offset (signed) | -9..+9 |
| 21 | backlight | 255 off, 1–10, 20–100 by tens; or 200 off, 201–208 (same scale as status byte 36) |
| 22 | gear compensation | 240–245 = 0.5, 1, 2, 3, 4, 5 |
| 23 | firmware update mode | not used by us |

Unencrypted heaters (18/20 B replies) take commands 1-4 only: the maker's app shows them no settings, timer or clock.

New PIN: with the controller in Bluetooth pairing mode, the heater adopts the PIN of the next status request. It answers only
its own PIN, so ask again with the new one to be sure.

Test vectors (PIN 1234): status `aa550c220100002f` · on `aa550c2203010032` · off
`aa550c2203000031` · mode level `aa550c2202010031` · mode temp `aa550c2202020032` ·
set 25 `aa550c220419004b` · clock 510 `aa550c220afe0137`.

### AA55 plain status (18 or 20 B), little-endian
| Off | Field |
|---|---|
| 0-1 | `AA 55` |
| 2 | echo of cmd |
| 3 | running_state (0 off / 1 on) |
| 4 | error code |
| 5 | running_step: 0 standby, 1 self-test, 2 ignition, 3 running, 4 cooldown, 6 ventilation |
| 6-7 | altitude u16 LE |
| 8 | running_mode: 0 manual, 1 level, 2 temperature |
| 9 | mode 1: set level; mode 2: set temp |
| 10 | level − 1 (in modes 0/2 level = b10+1) |
| 11-12 | voltage u16 LE /10 |
| 13-14 | case temp i16 LE (°C) |
| 15-16 | cabin temp i16 LE (°C) |
Sample: `aa5500010303e8030108007e00c800190000` → state 1, err 3, step 3, alt 1000,
mode 1, level 8, 12.6 V, case 200, cab 25.

### AA66 plain (20 B)
Same as AA55 bytes 0–16 except error code at byte 17. Case temp heuristic: raw > 350 → raw/10.
Sample: `aa6600010003e8030108007e00c8001900030000`.

### Encrypted (48 B): XOR every byte with key "password" (70 61 73 73 77 6F 72 64), i % 8
Raw byte 1 = 0x34 → AA55-enc; 0x07 → AA66-enc. After decrypt, BIG-endian fields:
| Off | Field |
|---|---|
| 3 | running_state |
| 4 | error (AA55-enc) |
| 35 | error (AA66-enc) |
| 5 | running_step |
| 6-7 | altitude u16 BE (/10 per SP-HA doc — see note) |
| 8 | running_mode |
| 9 | set temp (if byte 27 == 1 value is °F) |
| 10 | set level (1–10) |
| 11-12 | voltage u16 BE /10 |
| 13-14 | case temp i16 BE °C |
| 15 | gear compensation, 240–245; anything else: not offered |
| 17 | 0xF0 = four levels |
| 19-20 | device clock, minutes since midnight (some boards only repeat the time last set) |
| 21-22 | timer start min |
| 23-24 | timer duration min |
| 25 | timer enabled |
| 26 | language (high nibble F: fixed) |
| 27 | temp unit, low nibble 0 °C / 1 °F (high nibble F: fixed) |
| 28 | tank volume index (20/21 = Bluetooth off/on) |
| 29 | pump type (20/21 = RF433 off/on) |
| 30 | altitude unit, as byte 27 |
| 31 | auto start/stop |
| 32-33 | cabin temp i16 BE /10 |
| 34 | temp offset i8 |
| 36 | backlight: 0 none, else a value as in command 21 |
| 37 | CO sensor present |
| 38-39 | CO ppm u16 BE |
| 40-43 | part number u32 LE (hex) |
| 44 | motherboard version (6 → TWX fault table) |

### Error tables
AA55: 0 none, 1 startup failure, 2 lack of fuel, 3 supply voltage overrun, 4 outlet sensor,
5 inlet sensor, 6 pulse pump, 7 fan, 8 ignition unit, 9 overheating, 10 overheat sensor,
11 CO warning, 50 low battery.
AA66 (alt): 1 supply voltage overrun, 2 low battery, 3 ignition unit, 4 pulse pump,
5 overheating, 6 fan, 7 intake air sensor, 8 lack of fuel, 9 overheat sensor, 10 startup
failure, 11 CO warning.
TWX (mb version 6): 1 startup failed, 2 out of fuel, 3 voltage, 4 exhaust sensor,
6 intake sensor, 7 oil pump, 8 fan, 9 ignition plug, 10 overheat protection, 11 heater temp sensor.

---
## 2. CBFF / FEAA "Sunster V2.1" — FFE0/FFE1 first, fallback FFF0/FFF1

### Encryption (both directions, whole packet)
Two repeating-key XOR passes, each index restarting at 0:
key1 = ASCII `passwordA2409PW` (15 B); key2 = MAC uppercase no colons (12 ASCII chars).
Vectors with MAC `DC32623528D3`:
- plain `feaa000009000000b1` → enc `ca884041485d4151c2`
- plain `feaa00000d000101010affffc0` → enc `ca8840414c5d405072008ffcbd`

### Command frame
```
FE AA 00 00 LEN_LO LEN_HI CMD1 CMD2 PAYLOAD... CHK
LEN = total frame length; CHK = sum(all preceding) & 0xFF
```
| Action | CMD1 CMD2 | Payload |
|---|---|---|
| status | 00 00 | — |
| PIN handshake | 06 00 | [pin%100, pin//100] (1234 → 22 0C); reply 86 00 payload[0]=01 ok |
| power on | 01 01 | mode, param, FF, FF |
| power off | 01 00 | mode, param, FF, FF |
| set level | 01 01 | 01, level, FF, FF |
| set temp | 01 01 | 02, temp, FF, FF |
| settings write | 03 01 | 13-byte snapshot (below) |
| factory reset | 03 03 | — ; the PIN is 1234 afterwards |
| new PIN | 06 00 | as the handshake, with the controller in pairing mode |
| 433 MHz remote | — | the AA55 command 17 with 20 off, 21 on, sent unencrypted; status b37 is then 20/21 |
Replies have CMD1 + 0x80. Run modes: 1 level, 2 temperature, 3 ventilation, 4 boost (UNCONFIRMED).
Vectors (decrypted): handshake `feaa00000b000600220ce7`; off temp 26 `feaa00000d000100021affffd0`;
on temp 26 `feaa00000d000101021affffd1`.

Settings payload (13 B), read-modify-write from last status; never send fields reported as 255:
0 altitude unit · 1 temp unit (status F0/F1 is written as 0/1: the 128/129 in the maker's code is never reached) · 2-3 zero · 4 temp offset (st 34) ·
5 language (35: 0 Off, 1 EN, 2 CN, 3 RU, 4 DE, 5 TR, 6 KO, 7 FR, 8 PL) · 6 tank (36) · 7 pump (37) · 8 backlight (38) · 9 startup temp diff (39) ·
10 shutdown temp diff (40) · 11 wifi (41) · 12 auto start/stop (42).
Clock write: the same message with 2-3 = 60h+m+0x8000 LE and 4-7 = year & 0xFF, month, day, weekday (Sunday 0).
Source: Spettacolo83/homeassistant-vevor-heater docs/protocols/CBFF.md, from the maker's app; not tried on a heater.

`AA 77` 10-byte notification = locked → send PIN handshake.

### Status (47 B decrypted; header `CB FF` or `FE AA 00 00 2F 00 80 00`)
| Off | Field |
|---|---|
| 2 | protocol version (1 → altitude whole units, else /10) |
| 10 | run_state: 1 off, 2 on, 3 cooling, 4 pumping, 5 standby, 6 fault ({2,5,6} = on) |
| 11 | run_mode 1 level, 2 temp, 3 vent, 4 boost |
| 12 | run_param (level or target) |
| 13 | now_gear (current level) |
| 14 | run_step: 1 self-test, 2 ignition, 3 heating, 4 cooling |
| 15 | fault display |
| 16 | fault family if ≥128: 128 XMZ, 129 TY, 130 JW (else b15 low six bits, family in its top two: XMZ, TY, DD1, DD2; a b16 below 128 alone is no fault) |
| 17 | temp unit low nibble 0 °C / 1 °F |
| 18-19 | cabin temp i16 LE, in the unit of byte 17 |
| 20 | altitude unit low nibble |
| 21-22 | altitude u16 LE (/10 unless version 1) |
| 23-24 | voltage u16 LE /10 |
| 25-26 | case temp i16 LE /10, in the unit of byte 17 |
| 27-28 | CO u16 LE /10 (raw 65530 and up = no sensor) |
| 29 | pwr on/off raw |
| 30-31 | hardware version u16 LE |
| 32-33 | software version u16 LE |
| 34 | temp compensation i8 |
| 35 | language (255 n/a) |
| 36 | tank volume index (0 "--", 1 5 L, 2 10 L … 10 50 L) |
| 37 | pump model (20/21 RF off/on; 0..3 16/22/28/32 µl) |
| 38 | backlight |
| 39 | startup temp diff |
| 40 | shutdown temp diff |
| 41 | wifi |
| 42 | auto start/stop (255 unsupported) |
| 43 | heater mode raw |
| 44-45 | remaining run time u16 LE (65535 n/a) |
| 46 | checksum (FEAA form) |
Real captured decrypted frame:
`feaa00002f00800001000100000000000000130001e40c7f00000000006e010000000000ffff0a020201000094816d`
→ cab 19 °C, altitude unit ft, altitude 330, 12.7 V, off, backlight 10, diffs 2/2, wifi 1.

Details reply (00 03 → 80 03): 8-11 part number u32 LE · 12-13 hardware · 14-15 software · 16-17 languages (bit n = language n+1) ·
26 modes if bit 7 is set (bit 0 level, 1 temperature, 2 fan only, 3 boost), else by board · 27 highest level (1 = 4, 2 = 5) · 28 = 1: timers in 5-minute steps.
Part 11240905: tank and pump are not supported, whatever the status says.
Offset ±15 °C / ±27 °F; restart difference 1–10 °C / 2–18 °F, stop 0–10 / 0–18. A new unit is written with all three converted.
Power on or off for a heater that names no mode (b11 = 0): `01 01` or `01 00` without a payload.
The maker's app (AirHeaterBLE and Sunster 2.2.000) sets the clock on connecting, hourly, and on opening the timer page; it reads the
AA66 clock bytes but never shows them. Facts above checked against it on 2026-12-24; not tried on a V2.1 heater.

Timers (heaters that answer with `FE AA` only): read `02 00` → `82 00`: byte 8 = kind << 4 | count, then one record each:
flags (bit 0 on, bit 7 = has a stop time) · days (255 every day, 0 or 254 once, else bit 0 Monday) · start h, m ·
run time in minutes u16 LE (0 until stopped), or stop h, m · mode, value (kind 1 has neither; 255 255 = none).
Write `02 02`: kind << 4 | count, the timer's number if there is more than one, then the same record.

Fault tables (by family byte 16):
TY (129): 1 startup failed, 2 out of fuel, 3 voltage anomaly, 4 exhaust sensor, 5 intake sensor,
6 oil pump, 7 fan, 8 ignition plug, 9 overheat protection, 10 heater temp sensor, 11 CO over limit, 50 low battery.
XMZ (128): 1 voltage, 2 low battery, 3 ignition plug, 4 oil pump, 5 overheat, 6 fan, 7 intake air sensor,
8 out of fuel, 9 overheat sensor, 10 second startup failed, 11 CO over limit.
JW (130): 0 combustion sensor open, 1 load short, 2 voltage too high, 3 voltage too low, 4 combustion
sensor short, 5 overheat sensor open, 6 overheat sensor short, 8 pump short, 13 ignition failure,
14 flameout, 18 plug open, 19 plug short, 21 main motor short, 25 pressure sensor low, 26 pressure
sensor high, 27 heater overheating, 29 motor not rotating, 32 control abnormal.

---
## 3. Sunster Neo / DZ06 — FFF0, WRITE = FFF1, NOTIFY = FFF2
Framing `HEAD LEN … CRC16`; `data[1] == len(data) - 2`; CRC16/MODBUS (poly 0xA001,
init 0xFFFF) appended BIG-endian. Advertised name `Air Heater`.

Startup (before polling); ts = epoch seconds + local UTC offset (4 B BE), password default
100000000 = `05 F5 E1 00`:
1. `29 0D 5C 00 | ts | password | 01 | CRC` → reply `5C 16` (24 B): byte4 min target, byte5 max.
2. `29 0D FF 00 | ts | 00000000 | 01 | CRC` → reply `A5 06 …` (run type, target b5, altitude b6-7 BE).
3. `29 0D 5D 00 | ts | password | 01 | CRC` → board info.

Control: `A5 09 01 OPCODE RUN_TYPE TARGET ALT_HI ALT_LO 01 CRC_HI CRC_LO`
Opcodes: 00 poll · 51 set params · 5A power on · 5C power off (cooldown). RUN_TYPE 1 level, 2 temp.
In level mode TARGET is still a temperature: levels 1-10 = 8, 11, 14, 17, 20, 23, 26, 29, 32, 35 °C.
Vectors: poll(1,8,alt 1) `a50901000108000101fde2` · set 30 °C `a5090151011e00010134eb` ·
on temp 30 alt 1500 `a509015a021e05dc011ee7` · off same `a509015c021e05dc0178e7`.

Status `5A 25` (39 B): b3 raw state · b4 fault (above 1: minus 1) · b5-6 voltage u16 BE /10 (older units: b6 only, so a value above 32 V falls back to it) · b15 target temp · b32-33 altitude BE ·
b34 run type · b35 cabin temp. States: 1 self-check; 1,2,4,5 running; 7,8 shutting down;
0 off; 160 standby; 170 cleaning; 171 fan. `5C 16` (24 B) startup reply: byte 4 min target,
byte 5 max target. Also in the status: b7-8 fan rpm · b11-14 glow plug (two u16, scale unknown) · b16 pump Hz x10 ·
b17 fuel % · b18-19 case temp i16 BE. All multi-byte values are BE.

From the maker's app (Sunster Neo), not tried on a heater:
- More opcodes: `50` fuel level back to full · `A1` clean-out · `AB` fan only. Clean-out and fan only start from standby.
- `5C 16` configuration: b3 fuel (1 diesel, 2 petrol, 3 methanol) · b6-7 pump Hz x10 min, max · b8-11 fan rpm min, max ·
  b12 glow plug (65 + 5n W) · b13 work mode (1 normal, 2 max heat) · b14 auto start/stop · b15 tank (5, 7, 9, 10, 15, 20 L) ·
  b16 pump (16, 22, 28, 32 ml). Write: `26 12`, reply bytes 2-16 with the change, `01`, CRC.
- `5D` board: b3-10 serial · b11-14 run time in minutes u32 · b15-16 ignitions · b17 temperature unit, b18 altitude unit
  (1 °C / m, 2 °F / ft; display only) · b20 voice. Write: `28 0C 01 unit altitude FF voice 00 00 00 00 01`, CRC.
- Timers, write only: `25 1F`, then start and stop for Monday to Sunday as u16 minutes (0x8000 on, 0x4000 every week), `01`, CRC.

---
## 4. ABBA (HeaterCC) — FFF0, NOTIFY = FFF1, WRITE = FFF2
Init: subscribe, poll. Clock packet: `BA AB 05 EA HH MM SS WD` + CHK, Sunday 0
(captured: `baab05ea0f2a040091`, Sunday 15:42:04).
Command = bytes + CHK where CHK = sum(all preceding) & 0xFF.
| Action | Bytes before CHK |
|---|---|
| status | BA AB 04 CC 00 00 00 (full `baab04cc00000035`) |
| power toggle | BA AB 04 BB A1 00 00 |
| set temp | BA AB 04 DB TT 00 UNIT (0 °C, 1 °F): not in the maker's app, but real controllers take 5-40 °C |
| level up / down | BA AB 04 BB A2 / A3 00 00 |
| ventilation | … A4 |
| high-altitude toggle | … A5 |
| auto start/stop toggle | … A6 |
| °C / °F | … A7 / A8 |
| m / ft | … A9 / AA |
| level mode / const-temp mode | … AC / AD (captured: `baab04bbac0000d0`, `baab04bbad0000d1`) |
| restart / stop differences: ask, write | BA AB 04 DC 00 00 00 · BA AB 04 DA start stop unit |
| timers: ask, write | BA AB 04 EC 00 00 00 · BA AB 24 ED + 35 bytes |

Replies: `AB BA 04 DC start stop unit CHK` (3-10 °C or 5-18 °F) and `AB BA 24 EC` + 35 bytes + CHK: Sunday to Saturday,
each start h, m, stop h, m, flags (0x10 on, 0x01 every week).
No absolute set-level: step with A2/A3, one at a time, and wait for the status to show each. One captured controller
stops at level 6.

Status (≥21 B, `AB BA 11 CC`): b4 status (0 off, 1 heating, 2 cooldown, 4 ventilation, 6 "pause" in the maker's app) ·
b5 mode (0 level, 1 temp, FF error) · b6 level/target/error code · b8 auto start/stop ·
b9 voltage whole V · b10 temp unit · b11 cabin raw−30 (°C) or raw−22 (°F) · b12-13 case u16 BE, in the unit of b10 ·
b14 altitude unit · b15 high-altitude mode · b16-17 altitude u16 BE.
Synthetic samples: `abba11cc01000700010c002e02bc000104d2000000` and
`abba11cc06ff2a00010c002d012c00010000000000`.
Errors: 2 voltage, 3 igniter, 4 fuel pump, 5 over-temp, 6 fan, 7 communication, 8 flameout,
9 sensor, 10 startup failure, 11/192 CO alarm.

---
## 5. Hcalory MVP1 / W1 (`0E04`) — FFF0, WRITE = FFF2, NOTIFY = FFF1
`00 02 00 01 00 01` · length from byte 8 on (2) · type · `00` · payload length (2) · payload · `CHK = sum(frame[8:]) & 0xFF`.
A button is type `04` with 9 payload bytes (8 × `00` + arg), so its bytes 7-8 are `0E 04`.

| Action | Arg |
|---|---|
| query | `0x00` |
| stop | `0x01` |
| start | `0x02` |
| step up / down | `0x03` / `0x04` |
| toggle auto start/stop | `0x05` |
| mode temp / level | `0x06` / `0x07` |
| fan only / clean-out | `0x08` / `0x0E` |
| toggle high-altitude mode | `0x09` |
| unit °C / °F | `0x0A` / `0x0B` |
| altitude m / ft | `0x0C` / `0x0D` (inferred, not seen on a heater) |

Status (≥32 B, header `00 01` or `00 03`, then `00 01 00 01 00`, dpID `23 03`, checksummed like a command): b23 auto
start/stop (1 on, 2 off) · b20 state · b21 mode (1 temp, 2 level, 3 fan, 4 clean-out) ·
b22 level (1–6) or target temp · b24–25 voltage u16 BE / 10 (fallback b25 u8 / 10) ·
b37 unit (1 = every temperature is °F; only if the frame is longer than 38) · b26/27–28 case temp sign + u16 BE / 10 · b29/30–31 cabin temp sign + u16 BE / 10.

b20 as bits: low two 0 stopped, 1 heating, 2 cooling the body, 3 fan · 0x20 pump on · 0x40 glow plug on. `FF` = fault, code in b21
(`F0`: code in b22). Codes 2-11, or on newer models the same number times 16 plus a detail (`0x31` glow plug open).
b32–34 altitude /10 · b36 high-altitude mode (1 on) · from 43 B: b38 altitude unit (1 ft), b39 sign and b40–41 altitude correction.

Timers, type `05`: payload `time(4) op`, op 0 read, 1 write, 2 clear; then per timer start h, m, stop h, m, on, days
(0x80 Sunday, 0x40 Monday … 0x02 Saturday; bit 0 is the heater's own mark). Time is local seconds since 1970 here, and
`HH MM SS WD` on MVP2. Altitude correction is type `09`: sign, u16 BE, unit.

Captured: heating `00010001000100230300001EFFFF01F40000000085014602007800102C00023000000000000100000000C9`,
off `00030001000100230300001EFFFF01F40000000000000002008200049C000262000000000001000000009D`.

### MVP2 — service BD39, WRITE = BDF7, NOTIFY = BDF8
Same status and `0E04` commands, plus (prefix, dpID, `00 00`, length, payload, CHK):
- PIN `0A 0C`: `01 D1 D2 D3 D4`, factory 0000. Reply `0B 0C`: `01 D1 D2 D3 D4 R`, R 1 accepted, 2 refused.
- Query `0A 0A`: `HH MM SS WD 00`, Monday 1; also sets the clock.
- `06 14` `00` → fuel used: b12–14 heating minutes, b15–16 litres, b17 hundredths. `06 39` `00` → firmware b12–14.
- CO: status b12–13 ppm (`FFFF` no sensor), b14–15 limit, b16 0 = stops at the limit. Set: `09 0D`: `01`, limit (3 B), 0 = off.
- Level `06 07`: `N` (1-10). Target `07 06`: `value unit` (0 °C, 1 °F).

- New PIN `0A 0C`: `02 D1 D2 D3 D4`, after signing in with the old one. Plain MVP2 has no PIN.
- Scenes `0B`: `op unit A1|A2 [target difference difference]`, op 0 delete, 1 save, 2 list, 10 run (only while heating).

Models, from the maker data in the advertisement (32 hex digits, `BD02` at 16): `06BD01` MVP2, `0102` MVP1.2, `0103` MVP1.3,
`0202` MVP2.2, `0203` MVP2.3, `0301`-`0303` MVP3 to MVP3.3. `ECB…` (12 digits) is MVP1. Clean-out: MVP2.3 and MVP3.3. CO limit: MVP2.2 and MVP2.3.

### FDIK A5.0 — FFF0, WRITE = FFF2, NOTIFY = FFF1 (captures by [Menno000](https://github.com/Menno000/fdik_heater))
Query `AA 55 02 CC 00 CD`. Buttons `AA 55 03 BB n CHK`: 1 power toggle, 2 up, 3 down, 4 fuel pump (off only; its state is not reported), 5 level mode, 6 temperature mode.
Replies, 7 B with an additive CHK: `BD state cabin+30 volts` (0 standby, 1 running, 2 cooldown, 4 ventilation) ·
`DD mode target level` (level 1-6) · `ED fault`.

---
## 6. HeatGenie / Boygu (`AA F2`) — Service `0x181A` (dynamic write + notify chars)
Protocol constants, nibble-wise CRC16-CCITT (poly `0x1021`, init `0x0000`), register map, and
E01–E16 fault bitmask adapted from Sebastian Majchrzak's MIT-licensed `diesel-heater-ble` /
`homeassistant-diesel-heater` (Copyright (c) 2025 Sebastian Majchrzak).

Command frame (8 bytes): `AA 00 CMD P1 P2 P3 CRC_HI CRC_LO`.
- `0x64` read (`kind 00 count`): `F1` firmware text, `F3` parameters, `F5` timers; the reply's byte 1 is n, then n × 4 + 4 bytes from offset 8, then two CRCs
- `0x61` button (`P1`: `1` on, `2` off, `8` °C, `9` fan only, `10` °F, `11` pump on, `12` pump off; `P2` nonce)
- `0x62` manual pump (`P1` seconds, 20-120; `P2` nonce), then button `11`
- `0x65` poll (`02 14 1E`)
- `0x66` short param (`P1`: `0` mode [`0` temp / `1` level / `2` automatic start/stop], `1` target temp, `4` restart difference `[unit, n]`, `2` target gear, `3` clock `[weekday << 5 | h, m]`, Monday 0)

Status (`AA .. F2`, 50/52 B, 40 register bytes from offset 8):
reg 0 state (`6` fault, `7` priming, `8` ventilation, `9`/`10` automatic start/stop, waiting if flag bit 7 is set) · reg 1 flags (pump, fan, glow, °F, mode) ·
reg 2–3 voltage u16 LE / 10 · reg 4–5 altitude u16 LE (8000 and up = sensor fault) · reg 10–11 pump Hz x10 ·
reg 12–13 glow plug W x10 (priming seconds in state 7) · reg 14–15 fan rpm · reg 30 `165` = automatic start/stop fitted · reg 31 restart difference · reg 6–7 cabin i16 LE / 10 ·
reg 8–9 case i16 LE / 10 ·
reg 16–17 intake temp · reg 18–19 outlet temp (`32760` = absent) ·
reg 20–21 error bitmask u16 LE (lowest set bit → `E01`–`E16`) · reg 32 set level · reg 33 set temp.

---
## 7. Webasto Cronus (ThermoConnect) — WRITE `2ed964d9-1371-45ee-a84b-1d134d5ce7b7`, NOTIFY `4229d528-33d0-4aa7-9af1-00b03fc128f9`
Question `00 00 00 00 55 00 01 ID`, one at a time. Answer: byte 4 `56`, byte 7 ID, byte 8 0 when accepted, byte 9 size, then the data. No checksum.
IDs: 17 kind (1 water heater), 32 temperature, 24 voltage; air heaters 26/36 state, 40 mode, 50 target, 53 run time, 48 interlock, 49 level.
How to start and stop one is not known, so only these questions are sent.
