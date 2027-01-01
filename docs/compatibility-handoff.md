# Resume here — manufacturer compatibility

Published [Windows beta.11](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/tag/v3.4.0-beta.11) (22b6ae7) and [Android beta.11](https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control/releases/tag/v3.4.0-beta.11) (367864e, build 36) on 2027-01-01. Stable remains 3.3.0. Both Info switches must be enabled to continue receiving previews. Pending stops stay with the original heater. FDIK reconnects wait for fresh power readings. Both repositories use feature/beta.

P02 simulations cover interrupted restores and matching a saved restore by address. See the live checklist for scope. Physical controller verification is still open.

Read the [live checklist](compatibility-tasks.md), [implementation plan](device-compatibility-plan.md) and [roadmap](../ROADMAP.md). Budget workers completed initial W03 and A01 assignments. The lead replaced inadequate assertions with transport-level tests. No background jobs remain.

## Verified changes

- After beta.11, not released. P03 is closed: keyboard use of questions on Windows and of the hold buttons on Android, an interrupted temperature drag, and Stop during an owed ending. 704 Windows tests, 9,475 Android unit tests and 84 emulator tests passed. No physical heater was used.
- Beta.11. On the release version, 696 Windows tests, 9,475 Android unit tests and 80 emulator tests passed. The APK installed over beta.10 on an emulator with its data kept, and as a fresh install. The exe started in demo mode with an empty profile, and after beta.10 on the same profile with its settings kept. The setup program was built but not run. The GitHub downloads match the local builds. In narrow Windows windows the page ends above Emergency stop, so nothing scrolls under it; test_page_layout.py checks that in Edge at every scroll position. No physical heater was used.
- Beta.10. 9,473 Android unit tests and 76 emulator tests passed. 684 of 685 Windows tests passed on the release version; the other, two-stage priming, asked for Prime before the link was up and the app refused. The test now waits for the link (0dd86f0, after the release tag) and passes under the load that broke it. The APK installed over beta.8 on an emulator, the exe started in demo mode, and the GitHub downloads match the local builds. No physical heater was used.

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

Beta.8 passed 627 Windows tests across seven pytest groups and 9,362 Android unit tests with zero skips on Android. Two earlier Android emulator tests used demo sessions. No physical heater was exercised. The commands below are for rerunning the suites.

GitHub SHA-256 digests matched the local builds. Both Windows files are unsigned. The APK passed apksigner verification.

| Asset | SHA-256 |
| --- | --- |
| Windows installer | `449a1d4edc9f5827945e49fee0da4a0d0d9d973b9774b19770b39c0a92ceaa0e` |
| Windows portable | `2a7bf372ae4687739f81a7bbfb639bef43325a7ad9950714341dde440ca4dd5a` |
| Android APK | `14aa05b4a98d8220a2f05a9b70726f08e4e19380f740e57f7d4dd1967311f493` |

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

3.4.0-beta.11 holds the M04 to M06 and R02 fixes. 3.4.0-beta.10 holds the work since beta.8; there was no beta.9: heating time across reconnects, P03 ownership, the heater picture with its ports and housed burner fan, the air in it, M01-M04 table and Webasto wording, T01 and the Hcalory run figures. See both changelogs.

1. Try beta.11 on a phone and a heater. First check: close the app during a burn and reopen it; heating time should carry on, marked (est.) for the time the app did not see.
2. Heater picture. The new design is in both apps (heater_app/web/scene.js, copied to Android by android/tools/gen_looks.js; the still drawing is in app.js and HeaterStill.kt). On a fast phone (Adreno 840, browser test at the app's size) the whole heater takes 3.7 ms, was 2.5 ms, at full sharpness; the burner close-up takes 10 ms, was 8.1 ms, at about 75 % sharpness, was 87 %. Cutting empty flame steps since then saves 5 to 10 % in the close-up. Left: a slower phone. The air winding into the burner is hard to see from the phone's viewing angle; turning that view is an open idea.
3. P03, M04 and the R02 screen checks are done. The keyboard fixes that closed P03 came after beta.11. The checklist has the details.
4. M05 and M06 are done with isolated samples; the fixes are in beta.11. Open: what a Neo that never reports its type should allow. BackgroundTest disconnect_at_once_leaves_without_waiting_for_an_owed_ending timed out once in a full emulator run (still reconnecting 15 s after Home) and passed 12 of 12 repeats; cause not found. The link only shows as ended once Android has closed it, so a slow Bluetooth stack is possible but not shown. The test now reports the app's state and the last log lines if it times out.
5. R01 and R03 release gates (R02 is done). Physical validation of P02, T01, Neo and the stepped heaters remains open.

Never use the owner's auto-connect profile for testing. Keep manufacturer apps, binary extracts, logs, real identifiers and signing material private. No real heater commands. Stable release checks remain open.
