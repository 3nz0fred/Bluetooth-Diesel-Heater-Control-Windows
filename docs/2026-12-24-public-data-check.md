# Check against public data, 24 December 2026

Every heater family the app supports was compared with public sources: commands, readings, fault codes,
limits and features. A difference was only treated as a mistake after a second look. No real heater was used.

**Sources**
- The maker's AirHeaterBLE app 1.08 (its own code), for the AA family. The strongest source here.
- `Spettacolo83/homeassistant-vevor-heater`: its documents and code, which cite the makers' apps and captures.
- Older public projects for the same heaters, used to spot disagreements.

Most of the sources outside the AA family trace back to that one project, so they are not independent.

## Fixed

| Heater | What was wrong | Evidence |
|---|---|---|
| AirHeaterBLE (AA55, AA66) | German and Russian swapped | Russian: the maker's app. German: public project |
| AirHeaterBLE (AA66) | Second fault family shown as "unknown" | Public project |
| Sunster V2.1 | Every language name wrong | Public project |
| Sunster V2.1 | Clock sync, clock marker in ordinary settings, unit markers | Public project |
| Sunster V2.1 | Faults given only by display number were missed | Public project |
| Sunster V2.1 | Remote-control setting shown as a pump type; fan level not read | Public project |
| HeaterCC | Level and temperature mode codes swapped | Captured packets, checked on the heater's display |
| HeaterCC | Target in degrees F marked as degrees C | Public project |
| Sunster Neo | Levels sent as 1-10 instead of 8-35 degrees C | Public project, and a message in our own notes |
| Sunster Neo | Faults not shown, states 3 and 6 unknown, tank and pump misread | Public project |
| Hcalory | Heater set to degrees F read as degrees C | Public project |
| HeatGenie | Weekday missing from clock sync | Public project (code only) |

## Checked and correct

- AirHeaterBLE: message layout, readings, mode, power, level and target commands, fault lists, timer.
- Sunster V2.1: encryption, PIN, power and level commands, readings, fault lists.
- HeaterCC: readings, fault list, power, steps, units, fan-only.
- Sunster Neo: sign-in, message checks, power and target commands.
- Hcalory: power, mode and step commands, readings in degrees C.
- HeatGenie: commands, readings, fault list, fuel priming.

## Added later the same day

Everything first listed here as "not changed" was then added, except the last table. None of it has been tried on a
real heater.

| Heater | Added | Evidence |
|---|---|---|
| AirHeaterBLE | 4 or 5 levels, and "Max Heat", by board | Public project |
| Sunster V2.1 | Fan-only and "Plus" by board type; the heater's own languages and highest level | Public project |
| HeaterCC | Clock sync; levels changed one confirmed step at a time, and the highest level learnt | Captured packet; captured 6-level controller |
| Hcalory | Automatic start/stop, temperature unit | Public project, captured status replies |
| Hcalory MVP2 (BD39) | Full support | Captured status and PIN replies; commands from the public project |
| Hcalory MVP1 | Replies starting `00 01` and `00 03` accepted (only `00 02` was) | Captured status replies |
| Sunster Neo | Supply voltage above 25.5 V | Public project |
| FDIK A5.0 | Full support | Captures published by Menno000 |

## Still not supported

| Heater | Why |
|---|---|
| Webasto Cronus, Belief/JP | No message from a real heater is public, and some models are water heaters. Guessing is not safe |
| MaXpeedingRods | Needs secret keys from the owner's cloud account, and is untested even in the public project |
| Hcalory models numbered after MVP2 on service FFF0 | Told apart by their advertisement; no capture of one |
