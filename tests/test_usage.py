import json

import pytest

from heater_app.protocols.base import HeaterState
from heater_app.usage import UsageTracker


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
    assert t.snapshot()["rate_lph"] == pytest.approx(0.16)
    t.update(run(10), now=1)
    assert t.snapshot()["rate_lph"] == pytest.approx(0.52)
    t.set_tank(5)
    t.set_fuel_left(5)
    t.update(run(10), now=1000)  # gap, not counted
    start = t.snapshot()["fuel_left_l"]
    now = 1000
    for _ in range(360):
        now += 10
        t.update(run(10), now=now)
    assert start - t.snapshot()["fuel_left_l"] == pytest.approx(0.52, abs=1e-6)


def test_gear_wins_over_set_level():
    t = UsageTracker(None, "a")
    t.update(HeaterState(phase="running", gear=10, set_level=1), now=0)
    assert t.snapshot()["rate_lph"] == pytest.approx(0.52)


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
    """Burn ~1.0 L at level 10 (0.52 L/h) and return."""
    t.update(run(10), now=0)
    now = 0.0
    target = 3600 / 0.52
    while now < target:
        step = min(10, target - now)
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
    assert a2.snapshot()["session_run_s"] == 0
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
    assert s["rate_lph"] == pytest.approx(round(0.52 * 1.04, 3))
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
    assert an_hour(10) == an_hour(10, burn=True) == (-180.0, 0.52)
    assert an_hour(9)[0] == an_hour(8)[0] == -2.5
    assert an_hour(5)[0] == 1.4 and an_hour(2)[0] == 4.0


def test_the_top_level_is_full_power_on_heaters_with_fewer_levels():
    assert an_hour(3, low=3, top=9) == an_hour(1)
    assert an_hour(9, low=3, top=9) == an_hour(10)
    assert an_hour(6, top=6) == an_hour(10)
    assert an_hour(1, top=6) == an_hour(1)
    assert an_hour(3, top=5)[1] == pytest.approx(0.34, abs=0.001)          # the middle


def test_fan_only_burns_nothing():
    t = UsageTracker(None, "v")
    for sec in range(0, 601, 10):
        t.update(run(8, mode="ventilation"), now=sec)
    s = t.snapshot()
    assert (s["fuel_left_l"], s["total_run_s"], s["soot_pct"]) == (s["tank_l"], 0, 0)
