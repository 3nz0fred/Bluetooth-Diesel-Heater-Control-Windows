# Bluetooth Diesel Heater Control v2 features — design (approved 2026-11-18)

## Intent
The user asked for: emergency stop, vent-only mode, turbo, priming, a shutdown sequence,
run time, fuel-level and time-left estimates, burn-off (soot clearing) on start/shutdown
with timers, animated graphics, button icons, a Simple/Colourful style option, and the
10 deferred review fixes.

## Decisions (user)
- **Priming: left out.** No heater protocol has a Bluetooth command to run the fuel pump.
- **Fan-only: opt-in.** AA66 `cmd 2 arg 3` is enabled by the reference implementation only on
  mainboard v3–5; the user's heater reports v0. An experimental Settings switch enables it;
  the app reports if the heater didn't switch.
- Everything else as proposed.

## Behaviour
- **Emergency stop** — always visible while connected; one click, no confirm. Cancels every
  programme and any in-flight command, sends the heater's stop immediately (bypassing the
  double-click latch and freshness gate), repeats each second until the heater reports it is
  off/cooling (max 10). The heater's fan cool-down still runs: no protocol has a hard stop,
  and cutting power while hot risks overheating.
- **Turbo** — level 10 for N minutes (15/30/60), then restore the previous mode + setpoint.
- **Burn-off** — level 10 for N minutes (default 10, 1–30). Triggers: after each start
  (once per heating cycle, when the heater reaches running), before each stop (part of the
  shutdown sequence), or now. Ends by restoring (start/now) or stopping (shutdown).
- **Shutdown sequence** — Stop → [burn-off if enabled and heating] → fuel off → fan cool-down
  (progress from heat-exchanger temperature, labelled approximate) → standby. "Stop now" skips.
- **Run time** — session heating time; total hours per heater (persisted, resettable).
- **Fuel** — tank size (default from the heater's tank setting, else 5 L), 0.16–0.52 L/h by
  level (adjustable), self-calibrates from litres added at refill, low warning at 15 %.
  Counts only while connected; labelled "estimate".
- **Safety around programmes** — engine lives in the backend; PC kept awake while a programme
  runs; resumes after reconnect; on app exit a shutdown sequence stops the heater now and
  turbo/burn-off restore the previous setting.
- **Graphics** — icons on every button; animated flame (burning), glowing plug (ignition),
  spinning fan (cool-down/fan-only), fuel gauge, countdown rings; Style: Simple | Colourful;
  reduced-motion respected.

## Approaches
Programme logic as a pure engine (`programs.py`) the controller ticks on each status, vs
timers inside the UI. Chose the engine: it survives UI reloads, is unit-testable, and the
controller owns every write to the heater.
