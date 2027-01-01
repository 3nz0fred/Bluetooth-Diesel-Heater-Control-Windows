import json

import pytest

from heater_app.protocols.base import HeaterState
from heater_app.usage import FUEL_PROFILES, UsageTracker


def run(level=5, **kw):
    return HeaterState(phase="running", gear=level, **kw)


def idle():
    return HeaterState(phase="standby")


def test_counts_only_while_running():
    t = UsageTracker(None, "a")
    t.update(idle(), now=0)
    t.update(idle(), now=10)
    s = t.snapshot()
    assert s["total_run_s"] == 0 and s["session_run_s"] == 0
    assert s["fuel_left_l"] == s["tank_l"]
    t.update(run(), now=20)
    t.update(run(), now=30)
    s = t.snapshot()
    assert s["total_run_s"] == 20 and s["session_run_s"] == 20
    t.update(run(), now=40)
    assert t.snapshot()["total_run_s"] == 30
    assert t.snapshot()["fuel_left_l"] < t.snapshot()["tank_l"]


def test_fuel_rate_by_level():
    t = UsageTracker(None, "a")
    t.update(run(1), now=0)
    assert t.snapshot()["rate_lph"] == pytest.approx(0.13)
    t.update(run(10), now=1)
    assert t.snapshot()["rate_lph"] == pytest.approx(0.40)
    t.set_tank(5)
    t.set_fuel_left(5)
    t.update(run(10), now=1000)  # gap, not counted
    start = t.snapshot()["fuel_left_l"]
    now = 1000
    for _ in range(360):
        now += 10
        t.update(run(10), now=now)
    assert start - t.snapshot()["fuel_left_l"] == pytest.approx(0.40, abs=1e-6)


def test_gear_wins_over_set_level():
    t = UsageTracker(None, "a")
    t.update(HeaterState(phase="running", gear=10, set_level=1), now=0)
    assert t.snapshot()["rate_lph"] == pytest.approx(0.40)


def test_gap_over_15s_not_counted():
    t = UsageTracker(None, "a")
    t.update(run(), now=0)
    t.update(run(), now=16)
    assert t.snapshot()["total_run_s"] == 0
    t.update(run(), now=31)  # exactly 15 counts
    assert t.snapshot()["total_run_s"] == 15


def test_tank_default_from_heater_setting():
    t = UsageTracker(None, "a")
    t.update(HeaterState(phase="standby", settings={"tank_volume": 1}), now=0)
    assert t.snapshot()["tank_l"] == 5
    t = UsageTracker(None, "b")
    t.update(HeaterState(phase="standby", settings={"tank_volume": 4}), now=0)
    s = t.snapshot()
    assert s["tank_l"] == 20 and s["fuel_left_l"] == 20
    t = UsageTracker(None, "c")
    t.update(idle(), now=0)
    assert t.snapshot()["tank_l"] == 5


def burn_one_litre(t):
    """Burn ~1.0 L at level 10 (0.40 L/h) and return."""
    t.update(run(10), now=0)
    now = 0.0
    target = 3600.001 / 0.40                   # just over the litre a refill needs
    while now < target:
        step = min(15, target - now)
        now += step
        t.update(run(10), now=now)
    assert t.used_since_refill == pytest.approx(1.0, abs=1e-6)


def test_refill_calibrates_factor():
    t = UsageTracker(None, "a")
    burn_one_litre(t)
    t.refill(1.2)
    s = t.snapshot()
    assert s["factor"] == pytest.approx(1.1)      # moves halfway towards the measured 1.2
    assert s["fuel_left_l"] == s["tank_l"]
    assert t.used_since_refill == 0

    t = UsageTracker(None, "b")
    burn_one_litre(t)
    t.refill(10.0)
    assert t.snapshot()["factor"] == pytest.approx(1.25)   # one refill moves it at most 25 %

    t = UsageTracker(None, "c")
    t.update(run(10), now=0)
    t.update(run(10), now=10)
    assert t.used_since_refill < 0.2
    t.refill(3.0)
    assert t.snapshot()["factor"] == 1.0


def test_refill_ignores_zero_and_small_samples():
    t = UsageTracker(None, "z")
    burn_one_litre(t)
    t.refill(0)                                   # "0" typed in the litres box: no calibration
    assert t.snapshot()["factor"] == 1.0
    t = UsageTracker(None, "s")
    t.update(run(10), now=0)
    for i in range(1, 140):                       # about 0.2 L: too little to judge from
        t.update(run(10), now=i * 10)
    assert 0.15 < t.used_since_refill < 1.0
    t.refill(5.0)
    assert t.snapshot()["factor"] == 1.0


def test_persists_per_device(tmp_path):
    p = tmp_path / "usage.json"
    a = UsageTracker(p, "A")
    b = UsageTracker(p, "B")
    a.update(run(), now=0)
    a.update(run(), now=10)
    b.update(idle(), now=0)
    b.set_tank(40)
    a.save()
    b.save()
    a2 = UsageTracker(p, "A")
    b2 = UsageTracker(p, "B")
    assert a2.snapshot()["total_run_s"] == 10
    assert a2.snapshot()["session_run_s"] == 10       # the last burn, until the heater lights again
    assert a2.snapshot()["tank_l"] == 5
    assert b2.snapshot()["tank_l"] == 40
    assert b2.snapshot()["total_run_s"] == 0
    data = json.loads(p.read_text())
    assert set(data) == {"A", "B"}


def test_remembers_when_the_heater_clock_was_set(tmp_path):
    path = tmp_path / "usage.json"
    t = UsageTracker(path, "A")
    t.save()
    assert t.clock_set is None and "clock_set" not in json.loads(path.read_text())["A"]
    t.set_clock((1346, 1.7e9))
    assert UsageTracker(path, "A").clock_set == (1346, 1.7e9) and UsageTracker(path, "B").clock_set is None
    for bad in ("x", [1346], [1440, 1.0], [-1, 1.0], [True, 1.0], [5, "x"], [5, None], [1.5, 1.0], {"a": 1}):
        data = json.loads(path.read_text())
        data["A"]["clock_set"] = bad
        path.write_text(json.dumps(data))
        assert UsageTracker(path, "A").clock_set is None
    t.set_clock(None)
    assert "clock_set" not in json.loads(path.read_text())["A"]


def test_low_flag_and_hours_left():
    t = UsageTracker(None, "a")
    t.update(run(5), now=0)
    t.set_fuel_left(0.5)
    s = t.snapshot()
    assert s["fuel_pct"] == 10.0 and s["low"] is True
    assert s["hours_left"] == pytest.approx(round(0.5 / s["rate_lph"], 2))
    t.set_fuel_left(4)
    assert t.snapshot()["low"] is False


def test_corrupt_file_starts_fresh(tmp_path):
    p = tmp_path / "usage.json"
    p.write_text("{not json")
    t = UsageTracker(p, "a")
    s = t.snapshot()
    assert s["total_run_s"] == 0 and s["rate_lph"] is None and s["hours_left"] is None
    t.update(idle(), now=0)
    t.save()
    assert "a" in json.loads(p.read_text())


def test_memory_only_never_writes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    t = UsageTracker(None, "a")
    t.update(run(), now=0)
    t.update(run(), now=10)
    t.set_tank(10)
    t.refill()
    t.save()
    assert list(tmp_path.iterdir()) == []


def test_setters_clamp():
    t = UsageTracker(None, "a")
    t.update(idle(), now=0)
    t.set_tank(1000)
    assert t.snapshot()["tank_l"] == 200
    t.set_fuel_left(500)
    assert t.snapshot()["fuel_left_l"] == 200
    t.set_tank(10)
    assert t.snapshot()["fuel_left_l"] == 10
    t.set_rates(1.0, 0.01)
    s = t.snapshot()
    assert s["lph_min"] == 0.05 and s["lph_max"] == 1.0
    t.update(run(5), now=1)
    t.reset_total()
    assert t.snapshot()["total_run_s"] == 0


def test_infinity_in_usage_file_is_ignored(tmp_path):
    import json
    p = tmp_path / "usage.json"
    p.write_text('{"A": {"total_run_s": Infinity, "fuel_left_l": NaN, "tank_l": 5}}', encoding="utf-8")
    snap = UsageTracker(p, "A").snapshot()
    json.dumps(snap, allow_nan=False)                         # must stay valid JSON for the UI
    assert snap["total_run_s"] == 0.0


def test_refill_typo_cannot_drag_calibration_far():
    t = UsageTracker(None, "x")
    burn_one_litre(t)
    t.refill(0.1)                                             # meant 1.0
    assert t.snapshot()["factor"] >= 0.8


def test_fuel_profiles_weight_and_soot(tmp_path):
    p = tmp_path / "usage.json"
    t = UsageTracker(p, "f")
    t.set_tank(20.0)
    t.set_fuel_type("hvo")
    t.update(run(10), now=0)
    t.update(run(10), now=10)
    s = t.snapshot()
    assert s["fuel_type"] == "hvo"
    assert s["rate_lph"] == pytest.approx(0.40)
    assert s["tank_weight_kg"] == pytest.approx(round(20.0 * 0.780, 2))
    assert s["fuel_weight_kg"] < s["tank_weight_kg"]

    # Low level builds soot on diesel; burn-off clears it
    t.set_fuel_type("diesel")
    for sec in range(25, 325, 15):
        t.update(run(2), now=sec)
    soot_diesel = t.snapshot()["soot_pct"]
    assert soot_diesel > 0.0

    for sec in range(325, 400, 15):
        t.update(run(10), now=sec, burn_off_active=True)
    assert t.snapshot()["soot_pct"] < soot_diesel

    t.reset_soot()
    assert t.snapshot()["soot_pct"] == 0.0


def test_soot_builds_the_same_on_every_fuel():
    """Nobody has measured soot by fuel in one of these heaters, so the estimate claims no difference."""
    def soot(fuel, level):
        t = UsageTracker(None, "s")
        t.set_fuel_type(fuel)
        for sec in range(0, 61, 15):
            t.update(run(level), now=sec)
        return t.soot_pct
    for level, per_hour in ((2, 4.0), (5, 1.4)):
        assert [soot(f, level) for f in FUEL_PROFILES] == [pytest.approx(per_hour / 60)] * 5


def an_hour(level, top=10, burn=False, low=1):
    """(change in soot in points, litres burned) over a minute, both as per hour."""
    t = UsageTracker(None, "s")
    t.set_tank(50)
    for sec in range(0, 3601, 15):                             # an hour at a low level: some soot to clear
        t.update(run(2), now=sec)
    soot, fuel = t.soot_pct, t.fuel_left_l
    for sec in range(3615, 3661, 15):
        t.update(run(level), now=sec, burn_off_active=burn, top=top, low=low)
    return round((t.soot_pct - soot) * 60, 2), round((fuel - t.fuel_left_l) * 60, 3)


def test_full_power_clears_soot_the_same_however_it_was_started():
    assert an_hour(10) == an_hour(10, burn=True) == (-180.0, 0.4)
    assert an_hour(9)[0] == an_hour(8)[0] == -2.5
    assert an_hour(5)[0] == 1.4 and an_hour(2)[0] == 4.0


def test_the_top_level_is_full_power_on_heaters_with_fewer_levels():
    assert an_hour(3, low=3, top=9) == an_hour(1)
    assert an_hour(9, low=3, top=9) == an_hour(10)
    assert an_hour(6, top=6) == an_hour(10)
    assert an_hour(1, top=6) == an_hour(1)
    assert an_hour(3, top=5)[1] == pytest.approx(0.265, abs=0.001)          # the middle


def test_fan_only_burns_nothing():
    t = UsageTracker(None, "v")
    for sec in range(0, 601, 10):
        t.update(run(8, mode="ventilation"), now=sec)
    s = t.snapshot()
    assert (s["fuel_left_l"], s["total_run_s"], s["soot_pct"]) == (s["tank_l"], 0, 0)


# Heating time follows the burn, not the connection.
def burn(t):
    s = t.snapshot()
    return s["session_run_s"], s["session_est"]


def test_heating_time_starts_again_at_the_next_ignition():
    t = UsageTracker(None, "a")
    for i, state in enumerate([idle(), run(), run(), HeaterState(phase="cooldown"), idle()]):
        t.update(state, now=i * 10)
    assert burn(t) == (20, False)                     # still shown while the heater is off
    t.update(HeaterState(phase="ignition"), now=50)
    t.update(run(), now=60)
    assert burn(t) == (10, False)
    assert t.snapshot()["total_run_s"] == 30


def test_heating_time_survives_closing_and_reopening_the_app(tmp_path):
    p = tmp_path / "usage.json"
    a = UsageTracker(p, "A")
    a.update(idle(), now=5, wall=1000)
    a.update(run(), now=10, wall=1005)
    a.update(run(), now=20, wall=1015)
    a.save()
    b = UsageTracker(p, "A")                          # a new process: another monotonic clock
    b.update(run(), now=3, wall=1315)
    assert burn(b) == (315, True)                     # nobody saw those 300 s
    b.update(run(), now=13, wall=1325)
    assert burn(b) == (325, True)
    assert b.snapshot()["total_run_s"] == 25          # fuel and total count only what was seen


def test_a_short_break_is_counted_without_being_an_estimate(tmp_path):
    p = tmp_path / "usage.json"
    a = UsageTracker(p, "A")
    a.update(idle(), now=0, wall=1000)
    a.update(run(), now=10, wall=1010)
    a.save()
    b = UsageTracker(p, "A")
    b.update(run(), now=1, wall=1018)
    assert burn(b) == (18, False)


def test_a_gap_while_reconnecting_is_counted_as_an_estimate():
    t = UsageTracker(None, "a")
    t.update(idle(), now=0)
    t.update(run(), now=10)
    t.update(run(), now=610)
    assert burn(t) == (610, True)


def test_a_burn_that_ended_while_the_app_was_closed_keeps_what_was_seen(tmp_path):
    p = tmp_path / "usage.json"
    a = UsageTracker(p, "A")
    a.update(idle(), now=0, wall=1000)
    a.update(run(), now=10, wall=1010)
    a.save()
    b = UsageTracker(p, "A")
    b.update(idle(), now=0, wall=9000)
    assert burn(b) == (10, True)
    b.update(run(), now=10, wall=9010)
    assert burn(b) == (10, False)


def test_the_end_of_a_burn_is_saved_at_once(tmp_path):
    p = tmp_path / "usage.json"
    a = UsageTracker(p, "A")
    a.update(idle(), now=0, wall=1000)
    a.update(run(), now=10, wall=1010)
    a.update(idle(), now=12, wall=1012)               # and the app is killed here
    b = UsageTracker(p, "A")
    b.update(run(), now=0, wall=5000)
    assert burn(b) == (0, True)                       # another burn, already lit when it was found


def test_a_heater_found_already_running_has_an_estimated_time():
    t = UsageTracker(None, "a")
    t.update(run(), now=0)
    t.update(run(), now=10)
    assert burn(t) == (10, True)


def test_a_day_old_or_backwards_clock_gap_is_never_added(tmp_path):
    p = tmp_path / "usage.json"
    a = UsageTracker(p, "A")
    a.update(idle(), now=0, wall=100_000)
    a.update(run(), now=10, wall=100_010)
    a.save()
    text = p.read_text()
    b = UsageTracker(p, "A")
    b.update(run(), now=0, wall=100_010 + 25 * 3600)
    assert burn(b) == (0, True)
    p.write_text(text)
    c = UsageTracker(p, "A")
    c.update(run(), now=0, wall=50_000)
    assert burn(c) == (10, True)


@pytest.mark.parametrize("bad", ["x", [], {"run_s": "9"}, {"run_s": -5, "at": 1, "on": True, "est": False},
                                 {"run_s": 5, "at": None, "on": True, "est": False},
                                 {"run_s": 5, "at": 1, "on": 1, "est": False}, {"run_s": True, "at": 1, "on": True, "est": False}])
def test_a_damaged_burn_record_is_ignored(tmp_path, bad):
    p = tmp_path / "usage.json"
    p.write_text(json.dumps({"A": {"total_run_s": 50, "burn": bad}}))
    t = UsageTracker(p, "A")
    assert burn(t) == (0, False) and t.snapshot()["total_run_s"] == 50


def test_an_unreadable_phase_does_not_end_the_burn():
    t = UsageTracker(None, "a")
    t.update(idle(), now=0)
    t.update(run(), now=10)
    t.update(HeaterState(phase="unknown"), now=12)
    t.update(run(), now=14)
    assert burn(t)[0] >= 12


# Fuel by the pump's own speed, where the heater sends it.
def pumping(hz="4.3 Hz", size="22 ml", phase="running", **info):
    return HeaterState(phase=phase, mode="level", set_level=10, info={"Fuel pump": hz, "Pump type": size, **info})


def test_fuel_follows_the_pump_speed_the_heater_reports():
    t = UsageTracker(None, "p")
    for hz, size, rate in (("4.3 Hz", "22 ml", 0.341), ("1.6 Hz", "22 ml", 0.127), ("4.3 Hz", "28 ml", 0.433), ("4.3 Hz", "Unknown (9)", 0.341)):
        t.update(pumping(hz, size), now=0)
        assert t.snapshot()["rate_lph"] == rate, (hz, size)
    t.update(HeaterState(phase="running", set_level=10, info={"Fuel pump": "4.3 Hz", "Pump flow": "16 ml"}), now=1)
    assert t.snapshot()["rate_lph"] == 0.248                      # Neo's name for it
    assert t.snapshot()["by_pump"] is True


def test_without_a_pump_reading_the_level_decides():
    t = UsageTracker(None, "p")
    for hz in ("Not reported", "0.0 Hz", "", "nan Hz", "x"):
        t.update(pumping(hz), now=0)
        assert t.snapshot()["rate_lph"] == 0.4, hz
    t.update(pumping("Not reported"), now=0)
    assert t.snapshot()["by_pump"] is False


def test_a_neo_that_hides_its_pump_speed_is_judged_by_its_fan():
    t = UsageTracker(None, "n")
    ranges = {"Pump range": "1.6 to 5.5 Hz", "Fan range": "1500 to 4500 rpm"}
    for rpm, hz in ((1500, 1.6), (3000, 3.55), (4500, 5.5), (5000, 5.5), (900, 1.6)):
        t.update(pumping("Not reported", **ranges, **{"Fan speed": f"{rpm} rpm"}), now=0)
        assert t.snapshot()["rate_lph"] == round(hz * 3.6 * 0.022, 3), rpm
    t.update(pumping("Not reported", **{**ranges, "Fan range": "0 to 0 rpm", "Fan speed": "3000 rpm"}), now=0)
    assert t.snapshot()["rate_lph"] == 0.4


def test_pumped_fuel_counts_from_ignition_but_not_while_priming():
    for phase, counted in (("ignition", True), ("priming", False), ("cooldown", False), ("running", True)):
        t = UsageTracker(None, "i")
        t.update(pumping(phase=phase), now=0)
        t.update(pumping(phase=phase), now=10)
        assert (t.used_since_refill > 0) is counted, phase
    t = UsageTracker(None, "i")
    for now in (0, 10):
        t.update(HeaterState(phase="ignition", set_level=10), now=now)
    assert t.used_since_refill == 0                               # no pump speed: nothing to count from


def test_a_refill_corrects_the_pump_apart_from_the_levels(tmp_path):
    p = tmp_path / "u.json"
    t = UsageTracker(p, "p")
    now = 0
    while t.used_since_refill < 1.0:
        t.update(pumping("40.0 Hz", "28 ml"), now=now)            # no such pump, but a litre is soon gone
        now += 15
    t.refill(t.used_since_refill * 1.1)
    assert (t.pump_factor, t.factor) == (pytest.approx(1.05), 1.0)
    again = UsageTracker(p, "p")
    again.update(pumping(), now=0)
    assert again.snapshot()["rate_lph"] == pytest.approx(0.341 * 1.05, abs=0.001)
    burn_one_litre(t2 := UsageTracker(None, "l"))
    t2.refill(1.1)
    assert (t2.factor, t2.pump_factor) == (pytest.approx(1.05), 1.0)


def test_every_fuel_is_pumped_at_the_same_volume():
    for fuel in ("diesel", "red_diesel", "winter_diesel", "kerosene", "hvo"):
        t = UsageTracker(None, "f")
        t.set_fuel_type(fuel)
        t.update(run(10), now=0)
        assert t.snapshot()["rate_lph"] == 0.4, fuel


def test_temperature_mode_ignores_the_last_manual_level():
    def rate(**kw):
        t = UsageTracker(None, "t")
        t.update(HeaterState(**{"phase": "running", "mode": "temperature", "set_level": 10, "set_temp": 20.0, **kw}), now=0)
        return t.snapshot()["rate_lph"]
    assert rate(cabin_temp=10.0) == 0.4                            # far to go: full power
    assert rate(cabin_temp=20.0) == 0.16                           # holding: level 2
    assert rate(cabin_temp=23.0) == 0.13                           # too warm: the lowest
    assert rate(cabin_temp=20.0, gear=5) == 0.25                   # the heater says
    assert rate(cabin_temp=None) == 0.25                           # nothing to judge from: the middle
    assert rate(cabin_temp=20.0, mode="level") == 0.4
    assert rate(cabin_temp=20.0, mode="boost", set_level=3) == 0.4


def test_untouched_old_rates_move_to_the_measured_ones_once(tmp_path):
    p = tmp_path / "u.json"

    def load(**kw):
        p.write_text(json.dumps({"A": {"lph_min": 0.16, "lph_max": 0.52, "factor": 1.0, "tank_l": 10.0, "fuel_left_l": 6.0, "used_since_refill": 1.3, **kw}}))
        return UsageTracker(p, "A")
    t = load()
    assert (t.lph_min, t.lph_max, t.fuel_left_l) == (0.13, 0.40, 6.0) and t.used_since_refill == pytest.approx(1.0)
    own = load(lph_max=0.45)
    assert (own.lph_min, own.lph_max, own.used_since_refill) == (0.16, 0.45, 1.3)
    learnt = load(factor=0.7)
    assert (learnt.lph_min, learnt.lph_max, learnt.factor) == (0.16, 0.52, 0.7)
    t = load()
    t.set_rates(0.16, 0.52)                                       # chosen on purpose, later
    assert UsageTracker(p, "A").lph_max == 0.52
