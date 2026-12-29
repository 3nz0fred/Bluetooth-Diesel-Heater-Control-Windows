# Resume here — manufacturer compatibility

**3.4.0-beta.8** (Android build 34). Stable remains 3.3.0. Both Info switches must be enabled to continue receiving previews. Pending stops stay with the original heater. FDIK reconnects wait for fresh power readings. Both repositories use feature/beta.

The P02 checks passed 623 Windows and 9,358 Android tests. P02 simulations cover interrupted restores and matching a saved restore by address. See the live checklist for scope. Physical controller verification is still open.

Read the [live checklist](compatibility-tasks.md), [implementation plan](device-compatibility-plan.md) and [roadmap](../ROADMAP.md). Budget workers completed initial W03 and A01 assignments. The lead replaced inadequate assertions with transport-level tests. No background jobs remain.

## Verified changes

- Beta.8 binds Android notification buttons to the displayed heater, checks direct command ownership on both platforms and discards delayed inputs during a switch. The Windows installer clears old shortcut arguments. See the checklist for tests.

- Beta.6 release notes warn that automatic burn switches carry over to another heater. Beta.7 P03 changes reset both on a change of heater, hide programme settings during reconnect and bind an open Turbo choice to the current device.

- P02 controller simulations complete for beta.6. Both platforms reject a queued V2.1 burn after capability withdrawal, keep Stop available, wait for a delayed FDIK level change on cancellation and keep a pending restore with its original address. See the checklist for wire traces and test names. The published beta.5 binaries predate these fixes.

- P02 after beta.5. On both simulated V2.1 controllers, an emergency stop after the first Turbo level frame cancelled the request. The trace contained at least two run frames, all with power off, through 600 ms after cancellation. See emergency_after_level_cancels_pending_power_on.

- Windows and Android block manual Turbo and burn-off if manual heating is unavailable. V2.1 waits for metadata and honours an explicit mask even if the previously reported mode is still displayed. Without an explicit mask, a completed metadata reply retains the board fallback.
- Automatic startup and pre-stop burns skip restricted profiles and stepped controllers without a usable level. The supported stop still goes out. Synthetic V2.1 tests check outgoing run commands.
- The second power-on frame previously repeated level 10 after the first correctly chose 4 or 5. Both platforms now project the bounded level. Tests inspect both frames at 4, 5 and 10.
- P04. Both controllers wait for the adjacent reported setting after each relative programme press. A missing reading stops the sequence. If the heater answers but doesn't move, the press is sent once more, then that level is taken as its highest. A later restore waits for three new readings before pressing again. Failed shutdown burns fall through to Stop. A restore before Stop has a one-second budget, so the next start may retain a different setting. Verify the actual setting on the controller.
- HeaterCC fake transports cover delayed replies, missing and repeated readings, interruption, stalled shutdown burn and delayed restore retries. No physical controller was used. Post-beta.3 tests simulate FDIK and Hcalory MVP1 ramping 3 to 6 and restoring 3 with delayed readings. The FDIK follow-up counts valid setting replies separately from running-state messages.
- Manual starts recheck connection, permissions and level range before each frame. Synthetic withdrawal between writes prevents power-on. Never blindly roll back the engine after a possible write.
- Both interfaces gate programme controls, settings and soot actions. Android alerts no longer guess level 10. FDIK and Cronus lack decoded exchanger readings, so tiles, history and labels are omitted. Heating charts use minimum and step and hide during ventilation.
- BD39 enabled start/end pairs require a later stop on the same day. Disabled entries and FFF0 variants retain their prior rules. Existing enabled overnight BD39 entries must be resolved before saving the list. Nothing is rewritten automatically. This follows recorded maker behaviour, not hardware confirmation.
- Windows now closes the event loop on the BLE thread. Earlier test runs passed assertions but failed with Windows invalid handle 0xc0000008 during interpreter garbage collection. The controller previously stopped its thread with an unclosed loop. A double-shutdown regression and full rerun passed after explicit cleanup. Monitor future exit codes.

## Results and exact commands

Historical pre-release baseline. Windows full run 590 passed, exit 0. Android 9,149 core and 184 app unit tests passed with no skips. Both Git diff checks passed. No device instrumentation, physical heater, app install, signed build or release in this pass.

~~~powershell
git -c core.fsmonitor=false status -sb
git -C android -c core.fsmonitor=false status -sb
git diff --check
git -C android diff --check
.\.venv\Scripts\python.exe -B -X faulthandler -m pytest -q tests --tb=short -p no:cacheprovider
Write-Output $LASTEXITCODE
node --check heater_app/web/app.js
Push-Location android
. .\env.ps1
.\gradlew.bat --offline :core:test :app:testDebugUnitTest --continue --max-workers=3
Pop-Location
~~~

## Next work in order

1. P03. Check all programme entry points, especially reconnect, stop-only devices and cancellation while a restore is waiting. Physical validation of P02 remains open.
2. Finish M04–06 with isolated demo screens. Check stale dialogs, cancellation access, unsupported rows, chart layout, tracking off and reconnect. Check legacy V2.1 units that might never answer the details request.
3. Extend M01–03. Windows tests/fixtures/reading-support.csv and Android app/src/test/resources/reading-support.csv are identical independent expectations for exchanger support only. Compare hashes after edits. Complete feature evidence per model.
4. T01. Verify V2.1 timer creation rights independently of live modes. Preserve timer-only Smart and unknown schedules. Then follow the checklist's release gates.

Never use the owner's auto-connect profile for testing. Keep manufacturer apps, binary extracts, logs, real identifiers and signing material private. No real heater commands. Stable release checks remain open.
