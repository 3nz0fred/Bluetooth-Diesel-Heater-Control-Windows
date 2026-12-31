"""Each heater against tests/fixtures/reading-support.csv: what the audit of reports and makers' apps says it has, no more and no less."""
import csv
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "tests/fixtures/reading-support.csv"
ROWS = [r for r in csv.DictReader(TABLE.open(encoding="utf-8"))]
HEATERS = json.loads((ROOT / "android/app/src/androidTest/resources/heaters.json").read_text(encoding="utf-8"))
SAMPLES = [r for r in ROWS if r["sample"]]
GLOW = {"no": set(), "raw": {"Glow plug (raw)"}, "watts": {"Glow plug"}, "on_off": set()}


def test_both_apps_hold_the_same_table():
    twin = ROOT / "android/app/src/test/resources/reading-support.csv"
    assert TABLE.read_text(encoding="utf-8") == twin.read_text(encoding="utf-8")
    assert {r["sample"] for r in SAMPLES} == set(HEATERS)              # no heater type is left out


@pytest.mark.parametrize("row", SAMPLES, ids=[r["sample"] for r in SAMPLES])
def test_a_heater_shows_what_it_reports_and_nothing_else(row):
    heater = HEATERS[row["sample"]]
    info, state = heater["state"]["info"], heater["state"]
    assert heater["family"] == row["family"]
    assert ("Fuel pump" in info) == (row["pump_hz"] == "yes")
    assert ("Fan speed" in info) == (row["fan_rpm"] == "yes")
    assert {k for k in info if k.startswith("Glow plug") and k != "Glow plug power"} == GLOW[row["glow"]]
    if row["pump_on"] == "no":
        assert state["pump_on"] is None
    if row["glow"] in ("no", "raw"):
        assert state["glow_on"] is None
    if row["exchanger"] == "false":
        assert state["case_temp"] is None


@pytest.mark.parametrize("row", SAMPLES, ids=[r["sample"] for r in SAMPLES])
def test_a_heater_offers_only_the_controls_it_has(row):
    heater, caps = HEATERS[row["sample"]], HEATERS[row["sample"]]["caps"]
    control = "read" if not caps["modes"] else "stop" if heater["stop_only"] else "full"
    assert control == row["control"]
    # a heater that can only be stopped keeps the ability, but nothing may use it; "when_reported" waits for the heater's details
    assert (heater["programmes_supported"] and not heater["stop_only"]) == (row["programmes"] == "yes")
    if row["control"] == "full":
        assert set(caps["modes"]) == set(row["modes"].split())
        assert "-".join(map(str, caps["level_range"])) == row["levels"]
        assert caps["absolute_level"] == (row["level_by"] == "value")
    timers = caps["timers"]
    if row["timers"] == "never_reported":
        assert timers and not timers["reported"]
    else:
        assert timers is None                       # none of the samples has reported any yet
