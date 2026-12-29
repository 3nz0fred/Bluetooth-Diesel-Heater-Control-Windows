# 3.4 compatibility task list

Read [handoff](compatibility-handoff.md) first. This is the live checklist for the [implementation plan](device-compatibility-plan.md). A tick covers the stated scope only. A and B refer to budget worker roles. Their first assignments have been independently revised and checked. The lead checks the diff, evidence and results independently.

## Batch 1 — programme protection

- [x] W01 Windows. Extend the existing V2.1 fake with optional mode metadata. Reproduce both manual starts with an explicit thermostat + ventilation profile. Verify replies, outgoing run frames and engine state before and after the guard.
- [x] W02 Windows. Refuse manual Turbo and manual burn-off when level mode is absent. Keep Stop and cancellation outside this requirement. Run focused controller, programme and capability tests.
- [x] W03 A. Add positive fake transport cases with manual mode available. Assert a supported start sends the right maximum and a refusal leaves an existing programme unchanged. V2.1 fake transport covers both start frames for 4, 5 and 10 levels. FDIK covers 6 by encoding three steps from 3. See P04 for the separate HeaterCC transport tests.
- [x] A01 B. Replicate W01 in Android core using FakeTransport and ControllerSafetyTest. Android controller tests verify no run frames on refusal and both frames on positive cases. The pre-fix transport failure was observed on Windows only. Smart preservation remains T01.
- [x] P01 Lead. Resolve eligibility for automatic startup and shutdown burn-off in both programme engines. Test a pre-existing enabled option on an incompatible controller. Startup must not send a level request. Shutdown must still send the supported stop without waiting for burn-off.
- [x] P02 Lead (controller simulations). Test metadata arriving late, stale mode conflicting with an explicit mask, device switch after decision, lost link and persisted programme on reconnect. Check identity and capability again before dispatch. Preserve valid pending endings and emergency priority. Never roll back an engine after a possible write.
- [ ] P03 A/B. Gate dashboard, soot action, settings, direct actions, notifications and shortcut entry points. Test supported, unsupported, reconnecting, read-only and stop-only states. Confirm a disabled automatic setting cannot silently affect another device.
- [x] P04 Lead. Verify stepped programme writes separately from ordinary setpoint changes. Check missing replies, repeated notifications and emergency interruption. Correct Android disconnect wording when the current level is unknown.

### Partial progress and evidence
- P02 after beta.4. On both platforms, simulated FDIK and MVP1 heaters dropped the link after accepting the first decrement from 6 to 5. Both resumed to 3 after reconnect, with presses issued at levels 3, 4, 5, 6, 5 and 4. See the restore_reconnect_after_first_decrement tests.
- P02 after beta.4. With a saved HeaterCC restore from 10 to 8, a fresh controller sent two decrements for the original address. A same-name heater at a different address received no steps in 5.5 seconds after fresh status. Windows reopened a temporary programme file. Android used the JSON-backed fake store. This does not establish that an outstanding ending survives an intervening device switch. See saved_restore_matches_address_not_display_name.
- P02 after beta.4, local simulations on both platforms. During shutdown, FDIK and Hcalory MVP1 disconnected after accepting the first increase from 3 to 4. Each stopped once after reconnect without another increase. With a queued FDIK emergency, settings alone and a delayed running report from the old session must send zero toggles. A new power report leads to zero if already off or one if running.
- P02 after beta.4, local simulations on both platforms. Block a switch to a same-name heater during normal stop, shutdown burn or queued emergency. Retain a pending stop across explicit disconnect and restart. An emergency during teardown stays with the first heater. See LinkSafetyTest and test_link_safety.py.
- P02 in beta.6. Both V2.1 simulators withdrew level support before and after a startup burn write. The first case now sends no burn. In the second case Stop changed from power bits [1, 1, 0] to [1, 0] by skipping the unsupported restore. See auto_burn_rechecks_mask.
- P02 in beta.6. FDIK automatic_ramp_interruption begins at 3. After one increase, temperature mode prevents further steps, emergency sends one toggle, and ordinary cancellation waits for the delayed 4 then returns to 3 with one decrement.
- P02 in beta.6. In pending_restore_survives_disconnect_until_original_confirms a same-name switch is refused during link loss, while the restore is unconfirmed and after explicit disconnect. Heater B accepts connection after A confirms and receives no restore. The saved HeaterCC test now also checks refusal before A resumes. Interrupted FDIK and MVP1 restores reject a different address after the first decrement.
- P02 after beta.5. On both simulated V2.1 controllers, an emergency stop after the first Turbo level frame cancelled the request. The trace contained at least two run frames, all with power off, through 600 ms after cancellation. See emergency_after_level_cancels_pending_power_on.
- P02. Both V2.1 fake transports now withhold device details until after a refused Turbo request. Late details alone send no run frame. A fresh request sends both frames at the reported maximum of four.
- P04 follow-up. On beta.2 both simulated HeaterCC controllers restored 10 to 8 while reporting success for 9 when the first decrement became visible only at retry. The working controllers wait for three more status updates after a retry and correct the observed overshoot. Repeated stale samples can still obscure a delayed command. Two lost increases can teach a false maximum until a higher reading arrives. Test longer delays and physical controllers before closing this risk.
- P02. Manual starts now recheck the connection and current programme capability before each frame. A simulated withdrawal between level and power blocks the second frame on both platforms.
- P03. Both dashboards, the soot action and programme settings consult programme eligibility. Check visible layouts, notifications, accessible actions and stale open dialogs. Verify cancellation stays reachable.
- P04. Android alerts no longer guess level 10 on link loss or missing data. Automatic burn requires a usable initial level on relative controllers. Both controllers now wait after every programme press. HeaterCC fake transports cover delayed, frozen and missing replies, failure during a pre-stop burn, interruption and repeated restore attempts. Post-beta.3 simulations cover FDIK and Hcalory MVP1 with delayed reports from 3 to 6 and back. With FDIK setting reports withheld, both published controllers sent two increases. The follow-up counts valid 0xDD reports separately so 0xBD running-state updates alone cannot trigger a retry. The first press can still take effect. Verify interrupted shutdown on hardware.

## Batch 2 — shared profile and presentation

M06 progress. The fuel charts and usage trackers now use the heating range minimum on both platforms. For 10 L at 0.2–0.5 L/h with selectable levels 3, 5, 7 and 9, expected rounded hours are 50, 33, 25 and 20. Windows beta.2 displayed 36, 29, 24 and 20. Verify tracking-off layouts separately.

- [ ] M01 A. Inventory features by family and variant from the plan. Record actual maker evidence, unknowns and deliberate exclusions. Keep private research local.
- [ ] M02 B. Create independent expected visibility and write-permission fixtures. Include unknown devices, disabled sensor sentinels and mode-only timer variants. Lead reconciles both sets before generating shared test vectors.
- [ ] M03 Lead. Extend existing capability types in both cores. Separate observed readings, selectable modes, supported heating steps, timers and app programmes. A cached layout never authorises a write.
- [ ] M04 A/B. Remove unsupported tiles, chart panes, labels and sensor alerts for FDIK and Cronus. Keep valid zero readings, standby placeholders and stale indicators distinct. Verify Glass and Calm reflow.
- [ ] M05 A/B. Test Neo non-air type with readings and supported Stop only. Check fan experimental opt-in, first pairing, incorrect PIN recovery and switching between same-name heaters.
- [ ] M06 A/B. Fix predictions for sparse levels and non-one minima. Do not use ventilation steps as heating levels. With tracking disabled retain decorative full tank and clean burner, pause estimates and preserve runtime.

### Partial progress and evidence
- M01–M04. First shared reading matrix in Windows tests/fixtures/reading-support.csv and Android app/src/test/resources/reading-support.csv. These are matching standalone test inputs, not copies of maker apps. Extend beyond exchanger eligibility. Compare both files after edits.
- FDIK and Cronus exchanger tiles, history, labels and accessibility descriptions are filtered in source. Device screenshots and a full alert/diagnostics sweep remain open. A missing reading does not imply an absent physical sensor.
- M06. Both charts use declared minima and increments and hide during ventilation. Sparse-range tests pass. Verify rendered charts and the tracking switch.
- M05. Stop-only profiles cannot start a programme. Audit other configuration groups and reconnect behaviour separately.

## Batch 3 — timers and release

- [ ] T01 Lead. Establish V2.1 create/edit rights separately from the live mode mask. Preserve Smart and unknown slots. Test no-mode, single, multi-slot, duration and end-time formats. Opening the editor must not modify schedules.
- [x] T02 A/B. Recheck BD39 maker behaviour. Test ordinary, equal and overnight pairs on BD39 plus the existing FFF0 codec behaviour. Enabled overnight pairs are refused on BD39 only. Actual firmware behaviour is unconfirmed.
- [ ] R01 Lead. Require failing-before/passing-after evidence for each defect. Run Windows full pytest with Node available and Android core, app and instrumented tests. Recheck test vector generation for unintended changes.
- [ ] R02 A/B. Capture compact and wide Windows, small and large phone, landscape, foldable, large fonts, Glass, Calm, tracking off, repeated reconnect and device switches. Lead compares against expected profiles and verifies emergency access.
- [ ] R03 Lead. Record unresolved hardware questions and blocked features. Reject unsupported writes, dropped stop obligations, altered timers or unexplained platform differences. Only with release authorisation update versions and changelogs, build, smoke-test upgrade and fresh install, verify hashes, tags and remote revisions.
