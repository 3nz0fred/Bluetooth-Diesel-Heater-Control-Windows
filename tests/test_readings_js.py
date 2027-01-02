"""Where the dashboard puts each extra reading (web/readings.js). Needs Node; skipped without it."""
import csv
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node is not installed")


def node(code):
    out = subprocess.run(["node", "-e", "const R=require('./heater_app/web/readings.js');console.log(JSON.stringify(" + code + "))"],
                         cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


INFO = {"Firmware": "2.1", "Fan speed": "2450 rpm", "Fuel pump": "2.1 Hz", "Outlet temp": "80 °C",
        "Something new": "7", "Run state (raw)": "3", "Tank": "", "Clock last set": "10:19"}


def test_heating_levels_exclude_fan_and_unsupported_power_steps():
    spec = "{modes:['level'],level_range:[3,9],level_step:2}"
    assert node(f"R.heatingLevels({spec}, 'running')") == [3, 5, 7, 9]
    assert node(f"R.heatingLevels({spec}, 'ventilation')") == []
    assert node("R.heatingLevels({modes:['temperature']}, 'running')") == []
    assert node("R.heatingLevels(null, 'unknown')") == []


def test_hours_use_first_and_last_selectable_levels():
    result = node("R.hoursAtLevels([3,5,7,9], 10, 0.2, 0.5, 1)")
    assert result == pytest.approx([50, 10 / 0.3, 25, 20])


def test_exchanger_support_follows_decoder_not_sample_availability():
    with (ROOT / "tests/fixtures/reading-support.csv").open(encoding="utf-8") as source:
        rows = list(csv.DictReader(source))
    families = [row["family"] for row in rows] + [None]
    assert node(f"{json.dumps(families)}.map(R.hasExchanger)") == [row["exchanger"] == "true" for row in rows] + [False]


def test_each_reading_goes_beside_its_part_or_in_a_tile_or_in_the_facts():
    got = node(f"R.split({json.dumps(INFO)}, true)")
    assert got["parts"] == {"fan": "2450 rpm", "pump": "2.1 Hz"}
    assert got["live"] == [["Outlet temp", "80 °C"]]
    # the clock leads, unknown readings are kept, raw codes stay on the Diagnostics page
    assert got["facts"] == [["Clock last set", "10:19"], ["Firmware", "2.1"], ["Something new", "7"]]


def test_part_readings_become_tiles_when_the_drawing_has_no_labels():
    got = node(f"R.split({json.dumps(INFO)}, false)")
    assert got["live"] == [["Fan speed", "2450 rpm"], ["Fuel pump", "2.1 Hz"], ["Outlet temp", "80 °C"]]


def test_an_unconfirmed_emergency_stop_never_says_the_fuel_is_off():
    near, away, done, failed = node("[['sending','connected'],['sending','reconnecting'],['confirmed','connected'],['failed','connected']]"
                                    ".map(a => R.emergencyText(...a))")
    for text in (near, away):
        assert "uel is" not in text
    assert "until the heater confirms" in near
    assert "may still be heating" in away and "as soon as it reconnects" in away
    assert "The heater confirmed: fuel is off" in done
    assert "Switch it off at the heater" in failed


def test_a_programme_that_ended_out_of_range_says_what_the_app_is_doing():
    stop, back, gone, estop, failed = node("[{finishing:'stop'},{finishing:'restore'},{},{emergency:'sending'},{finishing:'failed'}].map(R.endedAway)")
    assert "stopping the heater" in stop and "setting" not in stop
    assert "putting your previous setting back" in back
    assert "app" not in gone                      # nothing is being sent: it may have been changed at the panel
    assert estop is None and failed is None       # these have their own message


def test_a_part_that_is_off_says_so_instead_of_zero():
    assert node("[R.word('0 rpm','Off'), R.word('0 rpm','Running'), R.word('2.1 Hz','Off'), R.word(undefined,'Running')]") \
        == ["Off", "0 rpm", "2.1 Hz", "Running"]
    assert node("R.split(null, true)") == {"parts": {}, "live": [], "facts": []}


def test_a_programme_whose_time_ran_out_away_from_the_heater_says_it_is_not_over():
    back, stop, soak, early, here = node("[['turbo','restore',0,'reconnecting'],['burn_off','stop',0,'connecting'],['shutdown','stop',0,'reconnecting'],"
                                         "['turbo','restore',40,'reconnecting'],['turbo','restore',0,'connected']]"
                                         ".map(([program,then,remaining_s,link]) => R.overdueText({program,then,remaining_s}, link))")
    assert "out of range" in back and "may still be at full power" in back and "puts your setting back as soon as it reconnects" in back
    assert "stops the heater as soon as it reconnects" in stop and stop == soak
    assert early is None and here is None
    assert node("R.overdueText({program:'turbo',then:'restore',remaining_s:null}, 'reconnecting')") is None


def test_finished_never_claims_what_the_heater_has_not_confirmed():
    got = node("[['turbo','restore'],['burn_off','stop'],['shutdown',null]].map(a => R.finishedText(...a))")
    assert got == ["Turbo finished. Putting your setting back…", "Burn-off finished. Stopping the heater…", "Shutdown finished."]


def supply_alerts(family, *readings):
    """Which of the (seconds, volts) readings raise the low-voltage alert."""
    return node("(() => { const pa = {lowV:false, is24v:false}; return " + json.dumps(readings)
                + ".filter(([t, v]) => R.supplyAlert(pa, v, '" + family + "', t * 1000)).map(([t]) => t); })()")


def test_low_voltage_alerts_once_and_again_after_a_recovery():
    assert supply_alerts("AA66-enc", (0, 12.6), (1, 11.7), (2, 11.9), (3, 11.7), (4, 12.2), (5, 11.7)) == [1, 5]
    assert supply_alerts("AA66-enc", (0, 24.8), (1, 23.9), (2, 23.5), (3, 24.4), (4, 15.0)) == [2, 4]


def test_a_voltage_that_drops_out_neither_alerts_nor_repeats_one():
    assert supply_alerts("AA66-enc", (0, 0.0), (1, None), (2, 4.9), (3, 12.6)) == []
    assert supply_alerts("AA66-enc", (0, 11.5), (1, 0.0), (2, 11.5), (3, None), (4, 11.5)) == [0]
    assert supply_alerts("AA66-enc", (0, 11.5), (1, 0.0), (61, 11.5)) == [0, 61]       # off for a while: a new occurrence


@pytest.mark.parametrize("bad", [6553.5, 255, 36.1])
def test_an_impossible_high_voltage_never_makes_a_12_v_supply_look_low(bad):
    assert supply_alerts("AA55", (0, 12.8), (1, bad), (2, 12.8)) == []
    assert node(f"R.volts({bad})") is None


@pytest.mark.parametrize("family", ["ABBA", "FDIK"])
def test_whole_volt_heaters_alert_only_when_the_supply_is_certainly_low(family):
    assert supply_alerts(family, (0, 12), (1, 11), (2, 10), (3, 11), (4, 12), (5, 10)) == [2, 5]       # 11 can be 11.9 V
    assert supply_alerts(family, (0, 25), (1, 23), (2, 22)) == [2]
    assert supply_alerts("AA55", (0, 11)) == [0]                                                       # sent in tenths
    assert node(f"[R.supplyText(12, '{family}'), R.supplyText(12, 'AA55'), R.supplyText(0, 'AA55')]") == ["12", "12.0", "--"]


def test_exchanger_is_blank_only_when_the_heater_measures_nothing():
    got = node("[[0,0],[-17.8,0],[0,12.6],[165,0],[0,null],[null,12.6]].map(([case_temp,voltage]) => R.exchanger({case_temp,voltage}))")
    assert got == [None, None, 0, 165, 0, None]
