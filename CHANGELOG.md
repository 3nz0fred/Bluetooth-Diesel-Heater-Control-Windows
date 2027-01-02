# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/). Each release build also carries the git
revision it was built from (Settings → About, and the .exe's file properties).

## [3.5.0-beta.3] - 2027-01-02

### Fixed
- The Turbo and burn-off fixes in 3.4.2, listed below.

## [3.5.0-beta.2] - 2027-01-02

### Fixed
- Disconnecting or closing the app right after pressing Turbo no longer loses the end of that Turbo (also in 3.4.1).

## [3.5.0-beta.1] - 2027-01-02

### Added
- Give each heater your own name: the pencil beside its name in the side panel. It is used on the dashboard, in the list of heaters and in messages, with the Bluetooth name and address still shown in the list, so two heaters with the same Bluetooth name are easy to tell apart. The log and support report leave it out.
- Switch between your named heaters: press Switch beside Disconnect and pick one. The app connects straight to it without searching. A running Turbo or burn-off is ended first, and a heater that was about to stop is turned off. The app leaves only once the heater confirms it; if it can't, it says so and stays. While it switches, the heater you are leaving takes only a stop. The heaters you named are also listed when nothing is connected, where you can rename one or take it off the list.
- Each heater keeps its own PIN, Neo password and typed Bluetooth address, so you can switch between heaters with different PINs. Settings says which heater they are for. The PIN you have set now stays in use for every heater until you give one its own.

### Fixed
- Modes that can't be chosen right now, such as Auto start/stop while the heater runs, are dimmed. Before, they looked as if you could press them.

## [3.4.2] - 2027-01-02

### Fixed
- Pressing Turbo, then Cancel or Switch, then leaving straight away no longer leaves the heater on full power.
- If a Turbo's start doesn't reach a heater that is off, its level is put back. Before, the heater could stay set to full power for its next start.
- Cancelling a Turbo while the heater is still starting puts its level back, even if the heater hasn't lit yet.
- Choosing a level yourself ends a Turbo for good. Before, switching heaters straight afterwards could bring the Turbo back.
- A Turbo that never reached the heater is forgotten when you leave, so it can't change the level later.

## [3.4.1] - 2027-01-02

### Fixed
- Connecting again before a slow disconnect has finished works properly. Before, the app could lose track of the heater: it didn't reconnect after a dropped link, and the end of a running Turbo could be lost, leaving the heater on full power.
- Disconnecting or closing the app right after pressing Turbo no longer loses the end of that Turbo.
- Saving a new PIN, Neo password or Bluetooth address while the app is disconnecting no longer connects to the heater again.

## [3.4.0] - 2027-01-02

Everything from the 3.4.0 previews, listed in full under each beta below.

### Added
- **Include beta updates** in the Info tab, for anyone who wants to try new versions early. It is off unless you turn on both switches and confirm. Turning either off waits for a newer stable version.
- **Support report** in Diagnostics: a short text to send to whoever is helping you. You see it before you share it, and it leaves out names, Bluetooth addresses, serial numbers, PINs and passwords.

### Changed
- The heater picture follows a real burner, with an air intake and exhaust port, the burner fan in its own housing and air winding into the flame.

### Fixed
- **Turbo and burn-off on HeaterCC, FDIK and older Hcalory heaters** could leave the heater on a high level if one step was missed.
- **Emergency stop** on heaters with one start/stop button makes up to five real attempts if Bluetooth fails to send the press. It no longer says the fuel is off before the heater confirms it.
- A stop or a setting still to be put back stays with its own heater if you disconnect or switch heaters, and a command meant for one heater can't reach another.
- Reconnecting no longer hangs if Windows never finishes signing up for the heater's readings. A waiting emergency stop now goes out.
- Heating time follows the burn instead of the connection, so it carries on after you close the app or lose the link.
- The fuel estimate was too high, by about a fifth to a half at full power on ordinary heaters. Rates you set yourself, or that your refills have corrected, stay as they are. Soot builds up the same on every fuel.
- False low-voltage alerts on HeaterCC and FDIK heaters, and after an impossible voltage reading.
- Modes, levels and readings your heater doesn't have are no longer offered or shown.
- The page fits narrow and short windows and large text, and Emergency stop stays on screen.
- A copied log hides the PIN, Bluetooth address and serial number, as an exported one does.
- The demo heater works when you have set a PIN of your own. Before, it never answered.

## [3.4.0-beta.13] - 2027-01-01

### Fixed
- **HeaterCC and FDIK heaters, which have one start/stop button: pressing Stop twice can no longer start the heater again.** If the first press worked but the heater's readings then stopped arriving, a second press more than 6 seconds later went out as well and switched it back on. The app now waits until the heater has reported its state after a press before it sends another.
- A Turbo or burn-off that has ended is no longer picked up again at the next start if another program, such as antivirus, had its saved file open when the app went to delete it. The app now tries again until the file is gone, and does the same when it can't save one.

## [3.4.0-beta.12] - 2027-01-01

### Added
- Support report in Diagnostics: a short text to send to whoever is helping you. It says which heater type it is, what the app offers for it, its readings and how often each was missing, and what happened. You see it before you copy or save it, and it leaves out names, Bluetooth addresses, serial numbers, PINs, passwords and raw messages.

### Fixed
- A copied or exported log no longer shows a Sunster Neo's serial number. **Copy log** on Windows now hides the PIN and Bluetooth address the same way the exported log does; before, it copied them in full.
- HeaterCC and FDIK heaters send the supply voltage in whole volts, so 11.9 V arrives as 11 and could set off a false low-voltage alert. They now alert at 10 V or less, or 22 V or less on 24 V systems, and show 12 V instead of 12.0 V.
- An impossible voltage above 36 V shows as -- and is ignored. Before, one such reading made the app take a 12 V supply for a 24 V one and warn that it was low.
- The heat exchanger shows -- instead of 0 when the heater is measuring nothing. A real 0 degrees still shows.
- After a longer spell without a voltage reading, a supply that is low again raises a new alert.
- When a programme's time runs out while the heater is out of range, the card says it isn't over: the heater may still be at full power until the app reconnects and ends it. Before, it said 0:00 left, as if it had finished.
- The message at the end of a programme says your setting is being put back, or the heater stopped, instead of just finished. The heater may not have confirmed it yet.
- The fuel estimate was too high, by about a fifth to a half at full power on ordinary heaters. Level 1 to the highest level now counts as 0.13 to 0.40 litres an hour instead of 0.16 to 0.52, after published tests that measured the fuel. Rates you set yourself, or that your refills have corrected, stay as they are.
- Where the heater reports its pump speed (HeatGenie and some Neo), fuel is worked out from that and the pump's size, ignition included. A Neo that hides its pump speed is judged by its fan speed. Refills correct this separately.
- In temperature mode, fuel and soot no longer follow the last level you chose by hand, which could count full power while the heater idled. Unless the heater reports its level, they follow how far the room is from the set temperature.
- The fuel type no longer adds up to 4 % to the litres: the pump delivers the same volume of any fuel. It still sets the weight.
- Soot builds up the same on every fuel. Before, kerosene counted as a quarter of diesel's soot and HVO as a tenth, and no heater test backs those figures.
- Emergency stop on heaters with one start/stop button (HeaterCC and FDIK): if Bluetooth fails to send the press, the app now makes up to five real attempts, six seconds apart. Before, waiting between presses used up its tries, so it could give up after two and leave the heater on. Ordinary and programme stops that have to be repeated wait the same way.
- Reconnecting no longer hangs. If Windows never finished signing up for the heater's readings, the app stayed on "reconnecting" until you restarted it, and a waiting emergency stop was not sent. It now gives up after 10 seconds and tries again.
- An open question, such as the Turbo time or a factory reset, takes the keyboard. Before, Tab and Enter still worked the buttons hidden behind it, Start included. Tab now goes round inside it, Escape closes it, and you return to where you were.
- If the app closes a question by itself because the heater changed or went out of range, the next Enter presses nothing.
- If Windows interrupts a drag on the temperature dial, nothing is sent. Before, the dial kept following the pointer and the next release sent that temperature.

## [3.4.0-beta.11] - 2027-01-01

### Fixed
- The emergency stop no longer says the fuel is off before the heater confirms it. Out of range, it says the heater may still be heating and that the stop goes out as soon as it reconnects.
- A heater that can only be stopped (a Neo with another password or of another type, or a HeatGenie with a fault to clear) no longer gets any other command. Filling the tank or changing its size in the app used to send one to these Neos. The app's own fuel records still work.
- End turbo, End burn-off and Stop now on the programme card are greyed out while the heater is out of range, when pressing them could only fail.
- After a reconnect, the message about an ended programme no longer says your setting was restored when an emergency stop or a normal stop ended it.
- The STALE mark goes beside or under a reading's value. It used to cut off or break up the reading's name.
- In a narrow window, or with large Windows text, Emergency stop stays on screen in its own space at the bottom while you scroll, the page fits the width, and the still drawing replaces the live picture, which ran into the menu.
- In a short window, Disconnect and the theme button no longer drop off the bottom of the side panel.

## [3.4.0-beta.10] - 2026-12-31

### Changed
- The heater picture follows a real burner: an air intake and an exhaust port at the bottom, the burner fan in its own glass housing, air winding from the fan into the burner, a slotted flame plate, and a closed end on the exchanger. The still drawing in Calm mode shows the same parts.

### Fixed
- Heating time follows the burn instead of the connection. It carries on after closing the app, disconnecting or losing the link, and starts again at the next ignition. Time the app did not see is marked (est.). Total run time and the fuel estimate still count only what the app saw.
- Neo boards that send no pump speed show Not reported while heating instead of an idle pump.
- The log says why a connection was closed.
- Fuel, soot, tank, timer, scene, PIN and factory reset actions check that the heater they were meant for is still the one connected. An open question about one heater closes when another takes its place.
- The air in the live heater picture no longer runs backwards, jumps or tears when the fan changes speed.
- Webasto: parts of the picture say Not reported instead of Off, as this heater never says what it is doing.
- Hcalory: fuel used and heating time are labelled as this run's, and are read again about once a minute while it heats.
- Sunster V2.1 timers: trying fan only by hand no longer offers it for timers. Smart stays with the timers that have it, and a timer mode this app doesn't know is kept as it is.

## [3.4.0-beta.8] - 2026-12-29

### Fixed
- Power, programme and temperature controls now check the selected heater before dispatch. Switching heaters discards pending dial edits and delayed holds. Holding a keyboard key no longer repeats the command.
- Reinstalling refreshes the launch arguments on the app's Desktop and Start menu shortcuts so old demo or development options do not carry over.

## [3.4.0-beta.7] - 2026-12-29

### Fixed
- Identifying a different heater turns off automatic burn-off at startup and shutdown. Reconnecting to the same heater keeps both settings. Switching back requires enabling them again.
- Turbo duration choices are tied to the current heater and expire when control becomes unavailable. Programme settings stay hidden during reconnection.

## [3.4.0-beta.6] - 2026-12-29

### Fixed
- Automatic burn-off rechecks heating controls before sending. If the heater withdraws level control, Stop skips the optional level restore.
- Cancelling a stepped programme waits for an outstanding level change before treating the old setting as restored.
- Switching heaters waits for an unconfirmed restore on the original heater. Reconnect to that heater to finish the restore, even if another heater has the same name.

## [3.4.0-beta.5] - 2026-12-27

### Fixed
- Reconnecting to an FDIK heater now waits for a fresh power reading before sending a power toggle. Previously a queued emergency stop could restart a heater switched off at its panel while disconnected.
- A pending stop stays with the original heater across a disconnect or app restart. Switching heaters is blocked while that stop is outstanding, even when the heaters share a name.
- An emergency stop requested while switching heaters stays with the original heater.
- Late Bluetooth notifications from an earlier connection can no longer update the current session.

### Testing
- Simulated interrupted shutdown on FDIK and Hcalory MVP1.

## [3.4.0-beta.4] - 2026-12-27

### Changed
- To keep receiving previews after installing beta.4, open Info and turn on both **Include beta updates** and **I accept the beta risks**. Existing users need to enable the new second switch. Turning either off waits for a newer stable release without downgrading.
- Info picks one of ten remarks at random each time you open the tab.

### Fixed
- FDIK programme retries now count valid setting reports separately. In simulated tests, running-state messages alone could cause a second level increase when the first change had already taken effect.

### Testing
- Simulated FDIK and Hcalory MVP1 heaters completed Turbo from level 3 to 6 and back. If setting reports stop, check the actual level at the heater.

## [3.4.0-beta.3] - 2026-12-27

### Fixed
- Turbo and burn-off now check further readings after retrying a level change. This corrects a simulated case where cancelling Turbo reported level 9 while the heater reached 8.
- Fuel charts and consumption estimates use the heater's lowest selectable heating level, including ranges starting above 1.

### Testing
- Added simulated checks for late V2.1 device details and recovery from a falsely learned HeaterCC maximum. Long delays and stale readings remain possible.

## [3.4.0-beta.2] - 2026-12-27

### Fixed
- **Turbo and burn-off on HeaterCC, FDIK and older Hcalory heaters** could leave the heater on a high level. If one level step was missed, or the heater's highest level was below 10, the app never set your own level back. It now sends a missed step once more, learns the highest level, and keeps trying to set your level back.

## [3.4.0-beta.1] - 2026-12-27

Compatibility preview. Tested with simulated devices and unit tests.

### Added
- **Include beta updates** in the Info tab. Stable is the default. Enabling previews requires confirmation. Beta builds can have Bluetooth or control bugs. Turning previews off waits for a newer stable release without downgrading the installed app.

### Fixed
- **Turbo and burn-off** wait for the heater to report each expected level change before sending another up or down command. Automatic retries no longer repeat a restore command against the same unchanged reading. If a pre-shutdown burn stalls, the app skips the burn and requests Stop. Restoring the previous setting before Stop is limited to one second and may be incomplete.
- **Heater-specific controls** now follow the reported heating modes and level range. Sunster V2.1 waits for device details. Automatic burns skip heaters without a usable level, and power-on commands keep the selected level within the heater's range.
- **Readings and charts** hide unsupported exchanger readings on FDIK and Cronus. Heating charts use the device's level scale and hide during ventilation.
- **Hcalory BD39 timers** require enabled start and stop times to end later on the same day. Existing schedules are left untouched until edited. FFF0 models keep their previous rules.
- **Windows shutdown** closes the Bluetooth event loop to avoid an invalid handle error on exit.

## [3.3.2] - 2027-01-01

### Fixed
- A Turbo or burn-off that has ended is no longer picked up again at the next start if another program, such as antivirus, had its saved file open when the app went to delete it. The app now tries again until the file is gone, and does the same when it can't save one.

## [3.3.1] - 2027-01-01

### Fixed
- **Pressing Stop twice could start the heater again** on HeaterCC and FDIK heaters, which use one button for both start and stop. If no readings came back after the first Stop, a second Stop or an emergency stop a few seconds later was sent as well. The app now waits for a reading from the heater before it presses that button again.

## [3.3.0] - 2026-12-26

### Fixed
- **"Refilled" always marked the tank full**, however little you added. There are now three choices: **Filled to the top**, **Added this much** and **Set to this much**. The amount you add on the way still counts towards the fuel-use calibration at the next full tank.
- **Sunster Neo tank size** is now linked with the app's own, as on the other heaters. Before, a Neo set to 15 L started at 5 L in the app.
- **A tank size the heater doesn't have** (12 L, for example) no longer leaves the two different without telling you. **Tank size** says what the heater itself is set to.
- The demo heater listed the 433 MHz remote twice.

### Changed
- **Settings are easier to find.** Settings that belong together sit together, and nothing is listed twice:
  - The temperature differences come right after **Auto start / stop**, the CO limit after **Stop when CO is too high**, and the altitude after **High-altitude mode**. The differences and the CO limit hide while their switch is off.
  - Units, language, voice and backlight of the heater are grouped as **Heater's own display**. The pump type moved to **Installer settings** and asks before it is changed.
  - One fuel section: amount, tank size and fuel type. The tank sizes offered are the heater's own, where it has any.
  - **Low fuel** is one setting under **Alerts**: off, 10, 15, 20 or 25 %.
  - The heater clock has one row: sync automatically, or sync now.
  - AirHeaterBLE's daily timer has its own card.
  - The look, Calm mode and the fuel and soot labels are together under **Appearance**. PIN, Neo password, refresh rate and fuel use are under **Advanced**.
  - The switches under **Alerts** are greyed out while all alerts are off.
- **Filling the tank also sets the heater's own fuel level**, on heaters that keep one.
- **Automatic update check** moved to the **Info** tab, and **Keep a log** to **Diagnostics**.
- **FDIK's fuel pump button** moved from Settings to the main screen.

### Removed
- **Reset hints**.

## [3.2.0] - 2026-12-25

### Changed
- **Only what your heater supports is shown.** Modes, buttons and settings the connected heater doesn't have are gone, including the app's own settings that belong to another make. A mode the heater has but can't take right now is dimmed.
- **Older AirHeaterBLE heaters (unencrypted AA55 and AA66)** no longer show language, units, tank, offset, timer or clock settings. These heaters don't report any of them, and changes had no effect.
- **Automatic start/stop** is a setting only in thermostat mode on AirHeaterBLE and Sunster V2.1, and only while an Hcalory heater is on or already using it.
- **Sunster V2.1:** only the modes the heater lists, and no Wi-Fi switch. **Gear compensation** on AirHeaterBLE is gone: no heater offers it over Bluetooth.
- **Hcalory:** the app now reads which model it is and leaves out what that model lacks, such as clean-out, the CO limit or a PIN.
- **HeatGenie and Sunster Neo:** a fault, or a Neo heater with another password, now says what to do and leaves only Stop.

### Added
- **Units:** show everything in metric, imperial (°F, feet, UK gallons) or US (°F, feet, US gallons), or leave it as the heater has it. This covers temperatures, altitude, fuel, fuel weight and the heater's own settings. Only this app changes; nothing is sent to the heater.
- **12-hour or 24-hour clock** for timers, charts, the heater's clock and the log on screen. Timers still start at the same moment, and exported logs keep 24-hour times.
- **Estimated fuel and soot on the heater picture**, in the standard view and in Calm mode. Each has its own switch under **Fuel and run time**.
- **Change the heater's PIN** on AirHeaterBLE, Sunster V2.1 and Hcalory. The new PIN is saved only once the heater has answered to it; otherwise the old one stays in use. The heater must be off. AirHeaterBLE and Sunster V2.1 need their own controller in Bluetooth pairing mode first.
- **Factory reset** on Sunster V2.1, while the heater is off. The PIN goes back to 1234.
- **433 MHz remote** switch on Sunster V2.1 heaters that report it, and its "Smart" timer mode is kept as it is.
- **Hcalory scenes:** save, use and delete the two targets stored in the heater, and choose the fan speed in Fan only.
- **FDIK fuel pump button**, only while the heater is off. The heater doesn't report whether its pump is running, so the app asks first.
- **Sunster Neo installer settings:** fuel, glow plug power, and pump and fan speed limits, each with a warning before it is sent.
- **Webasto Cronus (ThermoConnect):** readings only. This app can't start or stop these heaters.
- **Sharper picture in standard mode:** smooth outlines instead of stepped ones, and a redrawn fan with full and short blades, a turned hub and a ribbed motor.

### Fixed
- **HeatGenie:** fan only, priming and automatic start/stop are offered only when the heater can take them.
- **Sunster Neo:** a heater that is on but resting is no longer sent a start.
- **Fuel pump during ignition:** the picture showed it running from the start, when only the glow plug is on. It now follows the pump on HeatGenie, Sunster Neo and Hcalory heaters. Other makes don't report it, so the pump stays still until the heater says it is heating, and the label says "Not reported".
- **Fan on the picture:** at higher levels it seemed to turn backwards or jerk. It now turns smoothly one way at every level.
- **Fuel in the pipe** only lights up while the pump runs.
- **Soot estimate:** full power now clears it as fast as **Burn off**, which is the same flame. It counted 72 times slower.
- **Fuel and soot estimates on heaters with fewer than ten levels:** the highest level now counts as full power. Fuel use there was shown too low, and soot as building up.
- **Fan only** on some AirHeaterBLE heaters was counted as heating and as using fuel.
- **Faults** show one number. Some showed the heater's own number next to a different one from its maker.
- **"Unknown" in the settings lists** looked like a choice you could never pick. It is gone; a value the heater hasn't sent yet says "Not reported yet".
- **An unfinished Turbo or Burn off** picked up after a restart now says so, and a failed ending is tried again on the next connection.
- **Emergency stop** now says whether the heater confirmed it.
- **Long readings** such as "212 h 13 min" ran into the next one in Calm mode.

## [3.1.2] - 2026-12-25

### Added
- **Heater timers:** see, set and switch off the start times stored in the heater itself, on Sunster V2.1, HeaterCC, HeatGenie, Sunster Neo and Hcalory heaters. They run even with this app closed, so nothing is sent until you press Save.
- **Fan only** on HeatGenie, Sunster Neo and Hcalory heaters, and **Clean-out** on Sunster Neo and Hcalory.
- **HeatGenie:** automatic start/stop on boards that have it, fan speed, fuel pump and glow plug readings, firmware and rated power.
- **Sunster Neo:** units, voice, max heat, auto start/stop, tank and pump size can now be changed. New readings include exchanger temperature, fan and pump speed, fuel level, run time and serial number.
- **Hcalory:** names for its faults, altitude with unit and correction, and high-altitude mode. MVP2 heaters also show CO, its limit and automatic stop, fuel used and firmware.
- **HeaterCC:** how far the room may cool or warm before automatic start/stop acts.
- **All readings on the main screen:** everything the heater sends is now in the panel left of the start button in standard mode, and under the main three in Calm mode, with no "More readings" to open. Fan speed, fuel pump and glow plug readings sit beside their parts on the picture.
- **Demo heater:** now has the features of every supported make: all modes, priming, timers, settings and readings. Its timers really start and stop it.
- **One scroll, one stage** in the standard view: a single turn of the wheel glides to the next part (heater, fuel, soot, last 15 minutes) in under half a second.
- **Sync heater clock automatically** (Settings, on by default): sets the heater's clock from this PC on connecting and every hour.
- **AirHeaterBLE:** gear compensation on heaters that report it, and Turkish and Korean voices.
- **Sunster V2.1:** self-test, ignition and fault stages, the part number, and the modes the heater itself lists.

### Fixed
- **AirHeaterBLE timer:** a new start time could be ignored until something else was sent. The clock, start time and run time now go out together, as in the maker's app. The run time goes up to 600 minutes in steps of 30, and the app says so when none is set, because some heaters then never start. The timer repeats every day.
- **A heater that is on but resting** (automatic start/stop) was shown as off or as heating on AirHeaterBLE, HeaterCC, Sunster V2.1 and Neo heaters. It now says "Waiting" and can be stopped.
- **Sunster V2.1:** starting no longer sets level 5 on a heater that hasn't named its mode. Settings and clock syncs now send units the way the maker's app does. Changing the unit converts the offset and the restart and stop limits.
- **HeaterCC:** Stop during fan only uses the fan's own button. Targets go from 5 to 40 °C.
- **HeatGenie:** 5 kW and 8 kW heaters showed the wrong power, and heaters without an altitude sensor showed 800 m. Fuel pump priming is now possible after a flame-out or failed ignition, for 20 to 120 seconds. Faults say whether it is a short or an open circuit.
- **Sunster Neo:** the altitude setting is no longer overwritten with the measured altitude, the target stays when you change mode, units show as set on the heater, and the timers you saved are remembered.
- **FDIK:** the level is read from the right byte.
- **Later Hcalory heaters** and **older Neo units** that never answered are now asked in their own way.
- **Exported logs** could show the password of a Sunster Neo heater. It is now hidden. If you exported a log from an earlier version with one of these heaters, don't share it.
- **Demo heater:** changing the level in fan only changed the target temperature instead.
- **HeatGenie** targets now cover 10 to 40 °C, and an altitude sensor fault is no longer shown as a height.
- **HeaterCC** heaters set to °F: the exchanger temperature was read as °C.
- **Hcalory** ignition, cool-down, fan and fault stages now follow the maker's own app.
- **CO on Sunster V2.1 heaters:** readings above 655 ppm were hidden as if there were no sensor. They are now shown and trigger the warning.
- **Sunster V2.1 heaters set to °F:** room and heat exchanger temperatures were read as °C. Sensor offset and restart limits now use the heater's own unit and range.
- **AirHeaterBLE heaters with a fixed °F display** were read as °C.
- **Backlight:** now uses the levels each AirHeaterBLE heater really has, including off.
- **Heater clock:** some AirHeaterBLE heaters only report the time their clock was last set, not the running time. After about 1½ minutes the app now shows it as **Clock last set** instead of the current time. Once you sync the clock from this app, it counts on from there and shows **Heater clock (est.)**.
- **Heat exchanger:** shows "--" instead of a false 0 °C on AirHeaterBLE heaters that only measure it while running.
- Tank size is hidden on AirHeaterBLE heaters that use that value for something else.
- Exported logs also hide half of the Bluetooth address when it is part of the heater's name, such as BYD-AABBCCDDEEFF.

## [3.1.1] - 2026-12-24

### Fixed
- **Exported logs no longer show the PIN of Hcalory MVP2 heaters.** If you exported a log from 3.1.0 with one of these heaters, don't share it.

### Changed
- Shorter wording about heater brands on the Info tab.

## [3.1.0] - 2026-12-24

### Added
- **Hcalory MVP2 heaters** (Bluetooth service BD39): readings, power, mode, level 1-10, target, clock and PIN. If your PIN setting is still 1234, the app tries Hcalory's factory PIN 0000 first.
- **FDIK A5.0 heaters:** readings, faults, power, mode, level 1-6 and target.
- **Max Heat** (AirHeaterBLE) and **Boost** (Sunster V2.1), shown as the Boost mode on the boards that have it, while the heater is running.
- **Fan only** on Sunster V2.1 boards that support it, without the experimental switch.
- **Level limits:** heaters with only 4 or 5 levels no longer offer 10 (AirHeaterBLE and Sunster V2.1).
- **Sunster V2.1 languages:** only the languages your heater has are listed, once it reports them.
- **HeaterCC clock sync.**
- **Hcalory:** auto start / stop and the temperature unit.

### Changed
- **HeaterCC, Hcalory (MVP1) and FDIK levels:** these heaters only have up and down steps. The app now sends one step at a time and waits for the heater to show it. If it won't go higher, the app says so and remembers the limit on HeaterCC. Turbo and burn-off still send their steps in one go.

### Fixed
- **Hcalory (MVP1):** replies from real heaters were not recognised, so these heaters probably never connected.
- **Sunster Neo:** a supply above 25.5 V (24 V systems) is now read correctly.

## [3.0.4] - 2026-12-24

### Fixed
- **Sunster V2.1 clock sync:** now sends the date and weekday with the time. It used to send four other settings where the date belongs.
- **Sunster V2.1 settings:** changing a setting no longer also marks the message as a clock change, which could make the heater misread it. Units are sent back in the form the heater expects.
- **HeatGenie clock sync:** now sends the weekday. It always said Monday before.
- **Voice language:** German and Russian were swapped on AirHeaterBLE heaters. Sunster V2.1 now has its own list; it used to show the wrong name for every language.
- **Sunster V2.1 faults:** a fault that the heater reports only by its display number is no longer missed. The fan level is read in fan-only mode, and the remote-control setting is no longer shown as a pump type.
- **AirHeaterBLE "AA66" faults:** a second family of fault codes now gets its proper name.
- **HeaterCC:** the buttons for level mode and temperature mode sent each other's code. A target in °F is now marked as °F.
- **Sunster Neo:** levels 1-10 are sent and read as the temperatures the heater uses for them (8-35 °C). Faults are now shown, two more running states are known, and tank size and pump type are read correctly.
- **Hcalory:** a heater set to °F is now read and adjusted in °F.

## [3.0.3] - 2026-12-24

### Fixed
- **Surprise me** in the look picker did nothing. It now picks a random colour each time.
- **Heater timer:** a start time of 04:15 or a run time of 4 h 15 min no longer makes that timer setting disappear.
- **Heater timer:** a run time the heater reports as unlimited now shows **No limit** instead of 65535, and an unset clock is no longer shown as a time.

## [3.0.2] - 2026-12-23

### Changed
- **Default Theme & Calm Mode:** New installs now default to **System**, **Slate**, **Glass** with **Calm mode** enabled. Existing users keep their saved theme and calm setting on update.
- **Clockwise Fan Animation:** Flipped the live 3D cutaway fan vanes to spin clockwise.

## [3.0.1] - 2026-12-23

### Changed
- **Fan:** drawn as the double-sided fan it really is, with one motor, an impeller on each side and curved turbo-style blades.
- **Heat exchanger:** the fins now run lengthways, in line with the airflow.

## [3.0.0] - 2026-12-23

### Added
- **Live glass heater:** the dashboard is now the heater itself, seen through a glass case: the fan turns, the glow plug glows, the flame grows with the level, the exchanger heats up and fuel pulses along the pipe, all from the heater's own readings. Scroll down for the fuel tank, the soot in the burner, and more readings; drag to turn it.
- **Theme engine:** pick **System**, **Light**, **Dark** or **Black**, then a colour theme on top: Ember, Amber, Sunset, Forest, Ocean, Colourful, Slate, Graphite, High contrast, or your own colour (with **Surprise me**). Panels can be **Glass** or **Flat**. Every combination is kept readable, and the picker shows the text contrast.
- **Track fuel and soot** switch (Settings → Fuel and run time). Off: the tank stays full and the burner clean, nothing is estimated and there are no low fuel warnings. Your saved figures are kept for when you turn it back on.

### Changed
- **Calm mode** (was Calm visuals): the classic dial with a still drawing of the heater. Nothing moves, and it uses the least power. Also used by itself on PCs without WebGL 2.
- The old themes, including Neon and Glass, are replaced. Your current theme moves to the nearest new look.
- The live picture draws nothing while the heater is off and still, and lowers its own detail if the graphics chip can't keep up.

## [2.6.5] - 2026-12-23

### Fixed
- **Bluetooth reconnecting:** automatic connects keep trying until the heater answers; a link that drops while the heater is being identified is retried instead of showing as connected but dead; the old connection is always fully closed before a new one is opened; and a link that keeps dropping is retried less and less often, up to every 15 seconds.
- **Finding the heater:** a slow or late first reply no longer ends in "didn't answer in any supported protocol".
- **Emergency stop:** can be pressed while the app is still connecting (it is sent first, once the heater answers), is repeated even when the heater stops replying, and is saved if the app closes before the heater confirms it.
- **Leaving the heater:** closing or disconnecting waits briefly for the heater to confirm a stop. If it doesn't, the app says the heater may still be running and sends the stop on the next connect.
- **Frozen screen:** a lost link, a cleared error or a finished scan now always shows straight away.
- **Wrong PIN:** no longer treated as a dead link, so the app stops reconnecting over and over.
- **HeaterCC:** an emergency stop pressed while a normal stop was still being sent now sends the stop at once instead of waiting six seconds, and never sends the on/off toggle twice.
- **Sunster V2.1:** changing the level straight after a start no longer cancels the start.
- **Encrypted AA55/AA66:** a blank reply is no longer read as "switched off" (which ended running programmes), and a reply with a lost packet no longer spoils the next one.
- **HeatGenie / Boygu:** the quick reply to a button press is now used instead of being thrown away.
- **Hcalory:** temperatures below zero show as below zero.
- **Stop straight after start:** the stop is repeated until the heater has really stayed off.
- **Dial:** the level ring, pending arc and neon ring now hide when they should.

## [2.6.4] - 2026-12-19

### Changed
- **New App & System Icon:** Replaced the icon with a detailed layered neon-ribbon flame flanked by dual cyan Bluetooth signal arcs (`assets/icon.png` and multi-size `assets/icon.ico`, 16–256 px, sharpened for taskbar/tray crispness).
- **Major GPU & CPU Optimization:** Removed continuous runtime `blur(68px)`/`blur(28px)` orb/prism animations behind `backdrop-filter: blur(28px)`, removed `background-attachment: fixed`, hid `.bg-scan` outside Neon themes, stopped `requestAnimationFrame` loops when idle/disconnected/hidden/off-tab/Calm (**0 FPS idle**), capped active animations to 30 FPS, replaced per-frame `ctx.shadowBlur`, skipped unchanged `tick()` renders and `renderCharts()` redraws, fast-pathed unchanged `snapshot()` polls, and cached `_persist_program()` signatures.

### Fixed
- **HeatGenie / Boygu Connection & Priming Reliability:** Widened 8-byte ACK framing to `0x40..0x4F`, enumerated all `(write, notify/indicate)` pairs in `0x181A` (preferring `notify` over `indicate`), added 2-attempt probe retry, raised `Reassembler` `stale_after_s` to `0.8 s`, and added active `0.5 s` status polling + Stage 1 exit cleanup during priming.
- **CBFF Standby Ventilation:** `cmd_mode("ventilation")` from standby now sends power-on (`True`) instead of power-off.

## [2.6.3] - 2026-12-15

### Fixed
- **HeatGenie / Boygu Fuel Pump Priming:** Switched priming to a confirmed two-stage handshake (`0x62` setup → wait for `0x57` manual pump state with live countdown and inactive actuators → `0x61 0x0B` start + confirm `pump_active`, with clean `0x61 0x0C` → `0x61 0x02` stop/exit), added `0x42` 8-byte ACK framing, and decoded `pump_active`, `fan_active`, and `glow_plug_active` component flags from status frames.
- **Fan-Only Mode Handling & Settings Availability:** Preserved `"ventilation"` mode in `AA` and `CBFF` `cmd_level()` when adjusting fan speed, exposed the Dashboard level control during `"ventilation"` on `AA*`/`CBFF`, and disabled **Try fan-only on this heater** in Settings with an explanation when connected to protocols without a Bluetooth fan-only command (`HEATGENIE`, `NEO`, `HCALORY`, `ABBA`).

## [2.6.2] - 2026-12-15

### Changed
- **Unified Tank Size Setting:** Merged Heater `Fuel tank volume` and Fuel `Tank size (litres)` into a single **Tank size** setting under **Fuel and run time** with preset chips (`5 L`–`50 L`) plus custom `0.5–200 L` capacity (auto-syncing the heater's onboard `tank_volume` when supported).
- **Balanced Two-Column Settings & Info Layout:** Switched Settings and Info to a two-column flex-stack layout (`.settings-cols` / `.settings-col`), eliminating large vertical gaps between cards.

### Fixed
- **In-App Updater BLE Handoff:** `AppUpdater.install()` now disconnects BLE synchronously before launching the installer (`before_launch=controller.disconnect`), and `install.ps1` waits up to 5 seconds for the running process to exit before overwriting `BluetoothDieselHeaterControl.exe`.
- **Stuck Device Buttons & Settings Input Errors:** `renderConnection()` now syncs `.device` button `disabled` state to `busy` after failed connects, and fixed `ReferenceError: renderConfig is not defined` on invalid custom Turbo/Burn-off inputs (`fillAppSettings()`).
- **Choice-Chip Contrast Across All 8 Themes:** Defined explicit `--accent`, `--on-accent`, and `--accent-text` tokens for every theme so active Fuel type, Turbo, and Tank size chips stay crisp and legible (fixing black-on-dark in Colourful Dark).
- **Idle ProgramStore Churn:** `ProgramStore.clear()` now tracks on-disk state and skips redundant `unlink()` calls on idle RX frames.

## [2.6.1] - 2026-12-14

### Changed
- **Windows ↔ Android Fuel & Soot UI Parity:** Matched the Windows Dashboard **Fuel Tank** and **Soot Buildup** cards 1:1 with Android's layout and graphics (vertical 3D animated glass fuel tank with cap, dual-phase waves, rising micro-bubbles, quarter ticks, and bottom pump pulse indicator alongside the combustion-chamber soot gauge, safety-gated `Burn off` button, and side-by-side grid). Replaced Turbo and Fuel Type dropdowns in Settings with quick-tap choice chips and an always-visible custom Turbo duration input.

### Fixed
- **Fuel / Soot / Mini-Chart Rendering:** Added the missing `esc` HTML-escaping helper in `heater_app/web/app.js` that caused a `ReferenceError` in `renderReadings()`.

## [2.6.0] - 2026-12-14

### Added
- **Wall-Clock Timer Delta Across Disconnects:** Disconnecting or closing the app during a timed **Turbo** or **Burn-off** programme now persists the programme without throttling the heater down, and subtracts elapsed wall-clock time on reconnect (restoring the previous setting immediately if already elapsed). Emergency stop, shutdown, and untimed "Until changed" turbo keep their safety-first exit paths.
- **Custom Timers & Tank Capacity:** Expanded **Burn-off length** to `1–60` minutes with a direct numeric input alongside the stepper, added a custom **Turbo** duration input (`1–240` minutes), and supports custom decimal tank capacities (`0.5–200 L`).
- **Fuel Type Profiles & Weight:** Added 5 fuel profiles (`Standard Diesel`, `Red Diesel`, `Winter Diesel`, `Kerosene / Paraffin`, `HVO Renewable`) with energy-density burn-rate multipliers (`1.00×–1.04×`), live fuel weight (`kg`), and soot accumulation factors (`0.10×–1.05×`).
- **Animated Fuel Tank & Soot Buildup Cards:** Replaced the static fuel bar with a speed-reactive animated `#fuelTankCanvas` (dual-phase liquid slosh, rising micro-bubbles, fuel-feed pipe droplets to a pulsing burner node, low-fuel red pulse) and added a **Soot buildup (estimate)** `#sootCanvas` card (chamber wire-mesh gauge with progressive carbon specks, ember burn-off animation, and `Cleaned` reset; respects **Calm visuals**).

## [2.5.0] - 2026-12-11

### Added
- **Integrated Windows Updater:** Added GitHub Releases update checker & downloader (`heater_app/updater.py`), optional 24 h auto-check toggle in Settings (`update_check`), and **Updates** panel on the Info tab (HTTPS + redirect host allowlist, 50 MB size cap, path-traversal guard, and programme/emergency safety gate).
- **9-Theme System & Glass Dark Default:** Expanded themes to **System**, Dark editions (**Dark**, **Colourful**, **Neon**, **Glass**), and Light editions (**Light**, **Colourful Light**, **Neon Light**, **Glass Light**) with **Glass Dark** as the default Windows theme, a bottom-left grouped theme popover menu, drifting ambient orbs, frosted prism refraction & specular sheen sweeps, sweeping Neon laser scanlines, and a delicate pastel-white cast on **Colourful Light** (all paused by **Calm visuals**).
- **Procedural Heating-Status Animations:** Replaced static dial SVGs with HiDPI procedural Canvas `Flame` (5 noise-swayed tongues scaled by power level), `GlowPlug` (pulsing grooved coil + radial sparks), and `SpinningFan` (motion-blur blade trails + air swirls), matching Android alongside theme-aware `Sparks` and `HeatShimmer`.
- **Dashboard Drop-Down Data Panel & Fuel Card:** Grouped the Dashboard into the top 3 primary tiles (`Heat exchanger`, `Supply voltage`, `Fuel est.`), a collapsible **More readings** drop-down panel, and a dedicated **FuelCard** (`X.X L · Y % of Z L` + `Refilled`).

### Fixed
- **Tank Volume & Settings Sync:** Resizing the tank via Heater Settings (`tank_volume`) or Fuel Settings (`set_tank`) now updates `fuel_left_l` cleanly (scaling full tanks or preserving unmodified burn without clobbering manual overrides); `set_rates` recalculates `rate_lph`/`hours_left` immediately, `last_device` syncs live to the UI snapshot, and PIN/Neo-password saving avoids false validation errors on leading zeros/whitespace.

## [2.4.0] - 2026-12-11

### Added
- **Frosted Glass theme (`theme = "glass"`):** Midnight-slate ambient orb backdrop (`#0B1220`), native `backdrop-filter: blur(20px)` frosted cards/sidebar/modals, specular top-left highlight borders, and live theme preview card in Settings.
- **Windows BLE `Reassembler` & 30 s status watchdog:** Ported Android's stream frame reassembler (`heater_app/protocols/reassembler.py`) across all 6 protocols (`AA`, `CBFF`, `NEO`, `ABBA`, `HCALORY`, `HEATGENIE`) for reliable 23-byte MTU multi-chunk framing, plus a 30 s status watchdog and 3-failure poll-reconnect limit in `controller.py`.
- **Windows `ProgramStore` & `EndingHint`:** Persists active programmes across unexpected exits (`programme.json`, 12 h max age) and shows the dismissible one-time `"Why did my programme end?"` dialog with **Reset hints** in Settings.

## [2.3.0] - 2026-12-04

### Added
- **Full Windows ↔ Android feature, protocol, visual & safety parity:**
  - **Protocols & Detection:** Added native **Hcalory (MVP1 `0E04`)** protocol, `recognised_only` detection (`Hcalory MVP2 (BD39)`, `Webasto Cronus`, passive `HeatGenie / Boygu`), Neo `170` cleaning phase + `Level target` + `0x5C` config info, and fixed `CBFF` `temp_offset = -1` lockout, 12-hex MAC validation, and `ABBA` step clamping.
  - **Safety & Privacy:** Added `power(True)` cooldown/shutting-down guard, finite/range validation on `set_temp`/`turbo`/`burn_off_now`, `_override()` ordering after readiness checks, 1 Hz emergency poll clamping, implausible (`< 5.0 V`) voltage filtering/logging, `diagnostics_log` toggle, and MAC/PIN/Neo-password redaction in `export_log()`.
  - **Themes & Graphics:** Added 5-theme selector (`System`, `Dark`, `Light`, `Colourful`, `Neon` with 5 presets + custom glow/accent colour pickers), `Calm visuals` toggle, Neon diamond phase nodes & HUD dial ring, Colourful rotating dial halo, canvas spark/shimmer/glow-plug dial effects, level inner ring, pending dashed target arc, and `STALE` tile badges.
  - **Controls, Alerts, Settings & Info:** Added 600 ms hold-to-start/prime buttons, Turbo duration picker modal, one-tap Reconnect button, Dashboard `Total run time` + `Refilled` modal, disconnect-while-owing confirmation, in-app `AlertRules` (12V/24V auto-detect + hysteresis, CO, faults, fuel, programme/link), masked PIN/Neo inputs, `Set fuel left`, Reset confirmation modal, Diagnostics `Copy`, and a dedicated **Info** tab with Third-party notices viewer and repo links.

## [2.2.1] - 2026-12-04

### Added
- **HeatGenie / Boygu native support & fuel pump priming:** Promoted HeatGenie / Boygu out of experimental read-only opt-in to full native support, and added standby-only safety-gated fuel pump priming (`cmd_prime` via `0x62` setup + `0x61` pump on/off/exit, with live countdown from `registers[12..13]` LE).
- **Expanded `"Likely a heater"` BLE scan detection:** Added `0x181A` (HeatGenie / Boygu) and `0xBD39` (Hcalory MVP2) service UUIDs plus `"vevor"`, `"mudiro"`, `"warm drive"`, `"booyood"`, `"s-a2"`, and `"tb10"` name prefixes so compatible heaters without a heater name prefix still show the badge.
- **CBFF fan-only opt-in parity:** Wired `fan_only_opt_in` to `CBFFProtocol` (`ventilation` mode) alongside `AAProtocol`.

### Changed
- Removed the retired `heatgenie_controls_opt_in` toggle from Settings (`settings.json` ignores legacy keys cleanly).

## [2.2.0] - 2026-12-04

### Added
- **HeatGenie / Boygu (`AA F2`, service `0x181A`) support:**
  - Telemetry decoding (50/52-byte `F2` status reports with nibble-wise CRC16-CCITT validation, sub-zero °C/°F target handling, intake/outlet probe readings, and `E01`–`E16` fault descriptions).
  - Read-only by default with **Experimental controls for HeatGenie** (`heatgenie_controls_opt_in`) in Settings for power, mode, level, target temperature, °C/°F unit, and clock sync.
  - Service-scoped `0x181A` characteristic discovery in `BleTransport` and `detect.families_for_gatt`.

## [2.1.2] - 2026-12-03

### Added
- Native Windows installer (`BluetoothDieselHeaterControl-2.1.2-win64-setup.exe`, built via `installer\build_installer.ps1`) installing to `%LOCALAPPDATA%\Programs\BluetoothDieselHeaterControl` with Start Menu & Desktop shortcuts and Add/Remove Programs uninstaller.
- Dashboard UI screenshot in [README.md](README.md) (`docs/screenshots/win-dashboard.png`).

### Changed
- Added `repo_dump.txt` to `.gitignore`.

## [2.1.1] - 2026-11-30

### Changed
- Relicensed under the MIT License (previously GNU AGPL v3.0).

## [2.1.0] - 2026-11-30

### Changed
- Renamed to **Bluetooth Diesel Heater Control**: an independent app with no ties to
  any heater maker (disclaimer in the README). The program is now
  `BluetoothDieselHeaterControl.exe`, and the repository is renamed to match.
- Settings move to `%APPDATA%\BluetoothDieselHeaterControl`; your old settings are copied over
  automatically the first time you run this version.
- Exports go to `Documents\Bluetooth Diesel Heater Control`.
- New flame icon, shared with the Android app.

## [2.0.0] - 2026-11-19

### Added
- **Emergency stop**: always visible while connected. Cuts the fuel at once, cancels every
  programme and queued command, and re-sends stop until the heater confirms. It watches for
  8 s for a start that was already on its way, and is armed while the link is down so it goes
  out the moment the heater reconnects.
- **Turbo**: full power (level 10) for 15, 30 or 60 minutes, or until changed, then back to
  your previous setting.
- **Burn off soot**: full power for 1–30 minutes (default 10), now or automatically after
  each start and/or before each stop.
- **Shutdown sequence**: Stop runs burn-off (if enabled), fuel off, fan cool-down with
  approximate progress, then standby. "Stop now", or pressing Stop again, skips the burn-off.
- **Heating time, total hours, fuel left and time left** (estimates), with refill
  self-calibration and a low-fuel warning.
- **Fan-only mode** for AirHeaterBLE AA66 heaters, as an experimental opt-in.
- Icons on every control, dial animations (flame, glow plug, fan), countdown rings, and a
  **Simple / Colourful** style option.
- Windows sleep handling: programmes finish before the PC suspends.
- Version, revision and build date in Settings → About and in the .exe file properties.
- Licensed under the GNU Affero General Public License v3.0.

### Changed
- Programmes always put your setting back **before** stopping, never after. On Sunster V2.1
  heaters any level frame also means "power on".
- Every frame in a command batch is built from the state the earlier frames leave behind, so
  a start from off really starts at level 10 on every heater family.
- Programme endings (stop or restore) are re-sent until the heater confirms, and are shown as
  failed if it never does.
- Sunster V2.1: run steps 4/5 are recognised as cooling down / shutting down, and setpoint
  frames in the 10 s after a stop always say "off".
- Refill calibration needs at least 1 L used, is capped at the tank size, and moves the
  estimate by at most 25 % per refill.

### Fixed
- An emergency stop pressed while another command was being sent could be cancelled out.
- Stop during turbo could leave the heater set to level 10 for its next start.
- "Burn off after each start" fired when the app connected to a heater already running, or
  after an emergency stop.
- Changing the PIN, or a failed reconnect, abandoned a running programme.
- Sleeping or closing with the link down lost a running programme.
- Settings or fuel files containing `Infinity`/`NaN` crashed or broke the app.

## [1.1.0] - 2026-11-18

### Fixed
- A double-clicked Stop could restart the heater (start/stop latch, button disabled while
  pending).
- Commands could be built from stale state after a reconnect (fresh-status gate).
- Sunster Neo commands could carry altitude 0; clock sync on Sunster V2.1 before any status
  could write zeros.
- A double-clicked device or Cancel while connecting could leave the heater's single
  Bluetooth link held (single-flight connect).
- A command reported as failed could still be sent later (cancelled on timeout).
- A target sent just after a mode change could be read as a level (AirHeaterBLE).
- Stop showed a false "didn't confirm" during cool-down.
- A slow cold start could leave the window without its backend.
- The development server accepted cross-site requests.
- HeaterCC fan-only, unknown Neo faults, clearer connect errors, failed probes, settings-file
  validation, setting range checks, PIN change reconnects, °F targets, stale-reading warning,
  and the timer warning.

## [1.0.0] - 2026-11-18

### Added
- First release: Windows app (single .exe) for Sunster and compatible diesel heaters over
  Bluetooth LE.
- Protocol auto-detection: AirHeaterBLE AA55/AA66 (plain and encrypted), Sunster V2.1
  (CBFF), Sunster Neo (DZ06) and HeaterCC (ABBA).
- Dashboard with a room-temperature dial, start/stop, thermostat or fixed level, run phase,
  readings and plain-language faults; History charts; Settings; Diagnostics log with export.
- Demo heater that runs through the same protocol code.
- Dark and light themes.

Versions 1.0.0 and 1.1.0 were built before this repository existed, so they have no tags.

[2.1.1]: https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/tag/v2.1.1
[2.1.0]: https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/tag/v2.1.0
[2.0.0]: https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows/releases/tag/v2.0.0
