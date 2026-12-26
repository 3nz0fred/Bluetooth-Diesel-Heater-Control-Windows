"""Adding fuel, filling the tank, and keeping the heater's own tank size and gauge in step."""
import pytest

from heater_app.config import DEFAULTS
from heater_app.controller import HeaterController
from heater_app.protocols.aa import AAProtocol
from heater_app.protocols.base import HeaterState, heater_tank
from heater_app.protocols.demo import DemoProtocol
from heater_app.protocols.neo import NeoProtocol
from heater_app.usage import UsageTracker


def burnt_one_litre(tank=20.0):
    t = UsageTracker(None, "a")
    t.set_tank(tank)
    t.set_fuel_left(tank)
    t.set_rates(1.0, 1.0)
    for i in range(365):
        t.update(HeaterState(phase="running", gear=10), now=i * 10.0)
    assert t.used_since_refill == pytest.approx(1.0, abs=0.02)
    return t


def test_adding_some_fuel_adds_only_that_much():
    t = UsageTracker(None, "a")
    t.set_tank(20)
    t.set_fuel_left(5)
    t.add_fuel(2)
    assert t.fuel_left_l == 7
    t.add_fuel(50)
    assert t.fuel_left_l == 20          # never more than the tank holds
    t.add_fuel(-3)
    assert t.fuel_left_l == 20


def test_fuel_added_on_the_way_counts_when_the_tank_is_filled():
    a, b = burnt_one_litre(), burnt_one_litre()
    a.refill(1.2)
    b.add_fuel(0.7)
    b.refill(0.5)                       # the same 1.2 litres, in two goes
    assert b.factor == pytest.approx(a.factor) and a.factor > 1.05
    assert b.added_since_refill == 0


def test_an_unknown_top_up_on_the_way_is_not_used_to_calibrate():
    t = burnt_one_litre()
    t.add_fuel(0.7)
    t.refill()                          # full, but nobody knows how much that took
    assert t.factor == 1.0 and t.added_since_refill == 0 and t.fuel_left_l == 20


def test_added_fuel_survives_a_restart(tmp_path):
    p = tmp_path / "u.json"
    t = UsageTracker(p, "a")
    t.set_tank(20)
    t.set_fuel_left(5)
    t.add_fuel(2)
    again = UsageTracker(p, "a")
    assert again.fuel_left_l == 7 and again.added_since_refill == 2


def test_the_heaters_own_tank_size():
    assert heater_tank({"tank_volume": 4}) == ("tank_volume", 20.0)
    assert heater_tank({"neo_tank": 4}) == ("neo_tank", 15.0)
    assert heater_tank({"tank_volume": 0}) is None      # off
    assert heater_tank({}) is None and heater_tank(None) is None


def test_a_new_heater_starts_with_its_own_tank_size():
    t = UsageTracker(None, "neo")
    t.update(HeaterState(phase="standby", settings={"neo_tank": 4}), now=0)
    assert t.tank_l == 15 and t.fuel_left_l == 15


@pytest.fixture
def ctrl():
    c = HeaterController(dict(DEFAULTS))
    c.sent = []

    def use(p, settings, **state):
        p.state = HeaterState(phase="standby", settings=dict(settings), **state)
        c._proto, c._link, c._fresh = p, "connected", True
        c.usage = UsageTracker(None, "x")
        c.usage.update(p.state, now=0)
        c.set_setting = lambda key, value: c.sent.append((key, value)) or {"ok": True}
        return c
    yield use
    c._proto, c._link = None, "idle"
    c.shutdown()


def neo_settings(**more):
    return {"neo_tank": 4, "pump_flow": 1, **more}


def test_tank_size_goes_to_a_neo_heater(ctrl):
    c = ctrl(NeoProtocol(), neo_settings())
    assert c.set_tank(20)["ok"] and c.sent == [("neo_tank", 5)] and c.usage.tank_l == 20


def test_a_size_the_heater_cannot_hold_stays_in_the_app(ctrl):
    c = ctrl(NeoProtocol(), neo_settings())
    assert c.set_tank(12)["ok"] and c.sent == [] and c.usage.tank_l == 12


def test_the_same_size_is_not_sent_again(ctrl):
    c = ctrl(NeoProtocol(), neo_settings())
    c.set_tank(15)
    assert c.sent == []


def test_a_tank_size_the_heater_refuses_is_reported(ctrl):
    c = ctrl(NeoProtocol(), neo_settings())
    c.set_setting = lambda key, value: {"ok": False, "error": "no answer"}
    r = c.set_tank(20)
    assert r["ok"] and c.usage.tank_l == 20 and "no answer" in r["notice"]


def test_filling_the_tank_also_sets_the_heaters_gauge(ctrl):
    c = ctrl(NeoProtocol(), neo_settings(), altitude=100)
    c.usage.set_fuel_left(3)
    assert c.refill(None)["ok"] and c.sent == [("reset_fuel", 0)] and c.usage.fuel_left_l == 15


def test_other_heaters_have_no_gauge_to_set(ctrl):
    c = ctrl(AAProtocol(), {"tank_volume": 4})
    assert c.refill(None)["ok"] and c.sent == []


def test_adding_fuel_leaves_the_heaters_gauge_alone(ctrl):
    c = ctrl(NeoProtocol(), neo_settings(), altitude=100)
    c.usage.set_fuel_left(3)
    assert c.add_fuel(2)["ok"] and c.sent == [] and c.usage.fuel_left_l == 5
    for bad in (0, -1, None, "x", float("nan")):
        assert not c.add_fuel(bad)["ok"]
    assert c.usage.fuel_left_l == 5


def test_the_demo_heater_lists_each_setting_once():
    p = DemoProtocol()
    p.encrypted = True
    p.state.settings = {"rf433": 0, "temp_unit": 0, "sound": 1, "tank_volume": 4, "co_limit": 200}
    keys = [s.key for s in p.capabilities().settings]
    assert keys.count("rf433") == 1 and len(keys) == len(set(keys))


def test_the_pump_type_is_an_installer_setting():
    p = DemoProtocol()
    p.encrypted = True
    p.state.settings = {"pump_type": 1}
    spec = next(s for s in p.capabilities().settings if s.key == "pump_type")
    assert spec.group == "installer" and spec.confirm
