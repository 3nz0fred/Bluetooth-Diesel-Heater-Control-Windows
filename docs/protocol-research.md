# Diesel heater BLE protocols — reference (updated v2.5.0)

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
| 11 | timer start (UNCONFIRMED) | minutes since midnight |
| 12 | timer run time (UNCONFIRMED) | minutes |
| 13 | timer enable (UNCONFIRMED) | 0/1 |
| 14 | language | 0 EN, 1 CN, 2 RU, 3 Silent, 4 DE (0-3 seen in AirHeaterBLE 1.08) |
| 15 | temp unit | 0 °C, 1 °F |
| 16 | tank volume | index 0–10 |
| 17 | pump type / RF433 | 0–3 = 16/22/28/32 µl; 20/21 = RF433 off/on |
| 18 | auto start/stop (encrypted variants) | 0/1 |
| 19 | altitude unit | 0 m, 1 ft |
| 20 | temp offset (signed) | -9..+9 |
| 21 | backlight | value |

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
| 19-20 | device clock, minutes since midnight |
| 21-22 | timer start min |
| 23-24 | timer duration min |
| 25 | timer enabled |
| 26 | language |
| 27 | temp unit 0 °C / 1 °F |
| 28 | tank volume index |
| 29 | pump type (20/21 = RF433 off/on) |
| 30 | altitude unit |
| 31 | auto start/stop |
| 32-33 | cabin temp i16 BE /10 |
| 34 | temp offset i8 |
| 36 | backlight |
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
Replies have CMD1 + 0x80. Run modes: 1 level, 2 temperature, 3 ventilation, 4 boost (UNCONFIRMED).
Vectors (decrypted): handshake `feaa00000b000600220ce7`; off temp 26 `feaa00000d000100021affffd0`;
on temp 26 `feaa00000d000101021affffd1`.

Settings payload (13 B), read-modify-write from last status; never send fields reported as 255:
0 altitude unit · 1 temp unit (status F0/F1 is written as 128/129) · 2-3 zero · 4 temp offset (st 34) ·
5 language (35: 0 Off, 1 EN, 2 CN, 3 RU, 4 DE, 5 TR, 6 KO, 7 FR, 8 PL) · 6 tank (36) · 7 pump (37) · 8 backlight (38) · 9 startup temp diff (39) ·
10 shutdown temp diff (40) · 11 wifi (41) · 12 auto start/stop (42).
Clock write: the same message with 2-3 = 60h+m+0x8000 LE and 4-7 = year & 0xFF, month, day, weekday (Sunday 0).
Source: Spettacolo83/homeassistant-vevor-heater docs/protocols/CBFF.md, from the maker's app; not tried on a heater.

`AA 77` 10-byte notification = locked → send PIN handshake.

### Status (47 B decrypted; header `CB FF` or `FE AA 00 00 2F 00 80 00`)
| Off | Field |
|---|---|
| 2 | protocol version (1 → altitude whole units, else /10) |
| 10 | run_state ({2,5,6} = on) |
| 11 | run_mode 1 level, 2 temp, 3 vent, 4 boost |
| 12 | run_param (level or target) |
| 13 | now_gear (current level) |
| 14 | run_step (raw) |
| 15 | fault display |
| 16 | fault family if ≥128: 128 XMZ, 129 TY, 130 JW (else b15 low six bits, family in its top two: XMZ, TY, DD1, DD2; b16 if those are 0) |
| 17 | temp unit low nibble 0 °C / 1 °F |
| 18-19 | cabin temp i16 LE °C |
| 20 | altitude unit low nibble |
| 21-22 | altitude u16 LE (/10 unless version 1) |
| 23-24 | voltage u16 LE /10 |
| 25-26 | case temp i16 LE /10 |
| 27-28 | CO u16 LE /10 (≥6553 = no sensor) |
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
byte 5 max target, plus tank/pump/work-mode metadata. Other bytes unmapped (log them).

---
## 4. ABBA (HeaterCC) — FFF0, NOTIFY = FFF1, WRITE = FFF2
Init: subscribe, poll. Clock packet: `BA AB 05 EA HH MM SS WD` + CHK, Sunday 0
(captured: `baab05ea0f2a040091`, Sunday 15:42:04).
Command = bytes + CHK where CHK = sum(all preceding) & 0xFF.
| Action | Bytes before CHK |
|---|---|
| status | BA AB 04 CC 00 00 00 (full `baab04cc00000035`) |
| power toggle | BA AB 04 BB A1 00 00 |
| set temp | BA AB 04 DB TT 00 UNIT (0 °C, 1 °F) |
| level up / down | BA AB 04 BB A2 / A3 00 00 |
| ventilation | … A4 |
| high-altitude toggle | … A5 |
| auto start/stop toggle | … A6 |
| °C / °F | … A7 / A8 |
| m / ft | … A9 / AA |
| level mode / const-temp mode | … AC / AD (captured: `baab04bbac0000d0`, `baab04bbad0000d1`) |
No absolute set-level: step with A2/A3, one at a time, and wait for the status to show each. One captured controller
stops at level 6.

Status (≥21 B, `AB BA 11 CC`): b4 status (0 off, 1 heating, 2 cooldown, 4 ventilation, 6 standby) ·
b5 mode (0 level, 1 temp, FF error) · b6 level/target/error code · b8 auto start/stop ·
b9 voltage whole V · b10 temp unit · b11 cabin raw−30 (°C) or raw−22 (°F) · b12-13 case u16 BE ·
b14 altitude unit · b15 high-altitude mode · b16-17 altitude u16 BE.
Synthetic samples: `abba11cc01000700010c002e02bc000104d2000000` and
`abba11cc06ff2a00010c002d012c00010000000000`.
Errors: 2 voltage, 3 igniter, 4 fuel pump, 5 over-temp, 6 fan, 7 communication, 8 flameout,
9 sensor, 10 startup failure, 11/192 CO alarm.

---
## 5. Hcalory MVP1 / W1 (`0E04`) — FFF0, WRITE = FFF2, NOTIFY = FFF1
7-byte prefix `00 02 00 01 00 01 00`, dpID `0E 04`, `00 00`, length `0x09`, 9 payload bytes
(8 × `00` + arg), trailing `CHK = sum(frame[8:21]) & 0xFF`.

| Action | Arg |
|---|---|
| query | `0x00` |
| stop | `0x01` |
| start | `0x02` |
| step up / down | `0x03` / `0x04` |
| toggle auto start/stop | `0x05` |
| mode temp / level | `0x06` / `0x07` |
| unit °C / °F | `0x0A` / `0x0B` |

Status (≥32 B, header `00 01` or `00 03`, then `00 01 00 01 00`, dpID `23 03`, checksummed like a command): b23 auto
start/stop (1 on, 2 off) · b20 state/step nibbles · b21 mode ·
b22 level (1–6), target temp, or fault code · b24–25 voltage u16 BE / 10 (fallback b25 u8 / 10) ·
b37 unit (1 = every temperature is °F; only if the frame is longer than 38) · b26/27–28 case temp sign + u16 BE / 10 · b29/30–31 cabin temp sign + u16 BE / 10.

Captured: heating `00010001000100230300001EFFFF01F40000000085014602007800102C00023000000000000100000000C9`,
off `00030001000100230300001EFFFF01F40000000000000002008200049C000262000000000001000000009D`.

### MVP2 — service BD39, WRITE = BDF7, NOTIFY = BDF8
Same status and `0E04` commands, plus (prefix, dpID, `00 00`, length, payload, CHK):
- PIN `0A 0C`: `01 D1 D2 D3 D4`, factory 0000. Reply `0B 0C`: `01 D1 D2 D3 D4 R`, R 1 accepted, 2 refused.
- Query `0A 0A`: `HH MM SS WD 00`, Monday 1; also sets the clock.
- Level `06 07`: `N` (1-10). Target `07 06`: `value unit` (0 °C, 1 °F).

### FDIK A5.0 — FFF0, WRITE = FFF2, NOTIFY = FFF1 (captures by [Menno000](https://github.com/Menno000/fdik_heater))
Query `AA 55 02 CC 00 CD`. Buttons `AA 55 03 BB n CHK`: 1 power toggle, 2 up, 3 down, 5 level mode, 6 temperature mode.
Replies, 7 B with an additive CHK: `BD state cabin+30 volts` (0 standby, 1 running, 2 cooldown, 4 ventilation) ·
`DD mode target level` (level 1-6) · `ED fault`.

---
## 6. HeatGenie / Boygu (`AA F2`) — Service `0x181A` (dynamic write + notify chars)
Protocol constants, nibble-wise CRC16-CCITT (poly `0x1021`, init `0x0000`), register map, and
E01–E16 fault bitmask adapted from Sebastian Majchrzak's MIT-licensed `diesel-heater-ble` /
`homeassistant-diesel-heater` (Copyright (c) 2025 Sebastian Majchrzak).

Command frame (8 bytes): `AA 00 CMD P1 P2 P3 CRC_HI CRC_LO`.
- `0x61` button (`P1`: `1` on, `2` off, `8` °C, `10` °F, `11` pump on, `12` pump off; `P2` nonce)
- `0x62` manual pump (`P1=1` start / `0` stop, `P2=20` seconds)
- `0x65` poll (`02 14 1E`)
- `0x66` short param (`P1`: `0` mode [`0` temp / `1` level], `1` target temp, `2` target gear, `3` clock `[weekday << 5 | h, m]`, Monday 0)

Status (`AA .. F2`, 50/52 B, 40 register bytes from offset 8):
reg 0 state (`7` priming, `8` ventilation) · reg 1 flags (pump, fan, glow, °F, mode) ·
reg 2–3 voltage u16 LE / 10 · reg 4–5 altitude u16 LE · reg 6–7 cabin i16 LE / 10 ·
reg 8–9 case i16 LE / 10 · reg 12–13 priming seconds remaining u16 LE ·
reg 16–17 intake temp · reg 18–19 outlet temp (`32760` = absent) ·
reg 20–21 error bitmask u16 LE (lowest set bit → `E01`–`E16`) · reg 32 set level · reg 33 set temp.
