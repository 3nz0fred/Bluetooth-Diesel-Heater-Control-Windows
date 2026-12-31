# Bluetooth Diesel Heater Control — product roadmap

Windows and Android, from the 3.3.0 baseline. These are proposals in priority order. Only the first milestone has an [execution plan](docs/device-compatibility-plan.md). Reconcile the Android repository's existing ROADMAP.md issue list at each planning review.

## Next — 3.4 candidate

**Make the app fit the connected heater.** Start with programme eligibility and stop handling. Finish with model-specific menus, readings, history, timer rules, accurate alerts and a versioned compatibility matrix. Ship when both platforms meet the acceptance checks. Defer speculative commands independently of UI fixes.

Published [Windows beta.10](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/tag/v3.4.0-beta.10) (3be2bff) and [Android beta.10](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control/releases/tag/v3.4.0-beta.10) (391c5d0, build 35). There was no beta.9. It adds the picture of a real burner, heating time that carries on across reconnects, ownership checks on saved figures, timers, PIN and reset, and one shared table of what each heater type reports.

**P03 remains open.** Check the dashboard, soot controls, open dialogs and keyboard or accessibility actions after switching heaters. Repeat during reconnect and in read-only and stop-only states. Verify cancellation remains reachable with a pending restore. Android Abandon still needs a notification test beyond the model. See the [handover](docs/compatibility-handoff.md).

## Following — reliability and diagnostics

| Opportunity | Smallest useful experiment | Decision measure |
|---|---|---|
| Bluetooth reliability | Replay refused writes, silent replies, late callbacks, reconnects and sleep. Compare owner-supplied, redacted sessions by phone and board. | Drops per connected hour, recovery time, stale duration and missed confirmations. Establish a baseline first. |
| Timed programmes | Simulate leaving range, process termination, screen lock and reconnect at expiry. Show who owns the timer and when an ending is unconfirmed. | No false completion, no wrong-device restore and explicit unresolved endings. |
| Sensor quality | Record availability and timestamps from the first connection through standby. Compare zero, invalid, missing and stale samples. | No false low-voltage alerts in known replays. No discarded valid zeros. |
| Support bundle | Preview and export a local, redacted capability summary and event timeline with one tap. | A reviewer can reproduce a mismatch without addresses, credentials or raw logs. |
| Continuous checks | Run both platforms against shared synthetic profiles on each change. Add screenshot checks for visibility and layout. | A deliberately introduced unsupported button or write fails review. |

## Later — better everyday use

- **My heaters.** Local nicknames, separate tank calibration and service history, favourite readings and per-device layouts. Prove isolation with two same-name devices before enabling quick switching.
- **Compatibility explorer.** Search model, board and firmware. Show supported controls, verified readings, evidence level and outstanding questions. Offer a demo of each profile without Bluetooth.
- **Better fuel and maintenance data.** Compare measured versus estimated fuel, add refill history, uncertainty bands and service reminders. Validate against observed refills before claiming improved accuracy. Keep tracking optional.
- **Useful history.** Overlay phases, mode changes, faults, reconnects and temperatures. Export selected periods locally. Distinguish missing samples from zero.
- **Accessible and efficient UI.** Benchmark Glass against Calm on integrated graphics and budget phones. Measure power, frame times, standby work and input latency. Explore high contrast, screen readers, larger controls, localisation and reduced motion.
- **Companion surfaces.** Prototype read-only Android widgets, Wear OS, Windows tray and compact dashboards. Always show data age and device identity. Measure battery cost before enabling background refresh.

## Explore — separate feasibility decisions

| Direction | First proof required |
|---|---|
| More manufacturers | Obtain permissioned model-specific examples for later Hcalory boards, Belief/JP, Webasto and other requested families. Start with identification and readings. |
| Missing manufacturer functions | Verify HeatGenie installer-field behaviour, model-specific clock and timer semantics, and hardware prerequisites. Leave uncertain writes unavailable. |
| Local Home Assistant integration | Demonstrate a read-only local bridge with explicit pairing, stale-state handling and no competing Bluetooth writers. |
| Vehicle or camper gateway | Compare a dedicated BLE bridge, authorised wired interfaces and supported external sensors against phone-only reliability and power use. |
| Manufacturer Wi-Fi or cloud | Assess documented APIs, permission, offline behaviour, account privacy and service lifetime. Keep local operation independent. |
| iOS, Linux and macOS | Prototype one read-only profile and measure Bluetooth lifecycle and packaging cost before choosing shared core versus native implementations. |
| Scheduling and remote controls | Compare heater-owned schedules with app-owned timers under power and network failure. Require separate safety review, explicit user control and trustworthy confirmation before adding actuation. |
| Firmware and recovery | Consider manufacturer-supported signed updates only when model matching, interruption recovery and rollback are documented and demonstrable. |

## How to choose the next item

Prioritise a reproducible wrong command or lost stop over new features. Then weigh affected devices, frequency, user benefit, evidence, implementation effort and long-term support. Each experiment ends with a measured result and a decision to ship, revise or park. Avoid permanent background services, cloud dependencies or a platform rewrite without a demonstrated benefit.
