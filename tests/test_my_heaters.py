"""Your own name for each heater, and two heaters with the same Bluetooth name that must never be mixed up."""
import json
import time

import pytest

from heater_app import config
from heater_app.api import Api
from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from tests.test_controller import CFG, wait_for
from tests.test_link_safety import Heater

A, B, SAME = "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02", "BYD-1"
NAMES = {A: "Van", B: "Workshop"}


@pytest.fixture
def two(tmp_path):
    """The app, with two heaters of one Bluetooth name in range."""
    made = []

    def _run(**cfg):
        t = {A: Heater(), B: Heater()}
        conf = {**config.DEFAULTS, **CFG, "heater_names": dict(NAMES), **cfg}
        c = HeaterController(conf, transport_factory=lambda a: t[a], usage_path=tmp_path / "usage.json",
                             save_config=lambda d: None, program_store=ProgramStore(tmp_path / "programme.json"))
        made.append(c)
        return c, t, Api(c, conf, save=lambda d: None, export_dir=tmp_path)
    yield _run
    for c in made:
        c.shutdown()


def go(c, address):
    assert c.connect(address, SAME)["ok"]
    assert wait_for(lambda: (s := c.snapshot())["link"] == "connected" and s["fresh"] and s["device"]["address"] == address, 15)


def test_names_are_cleaned_and_bad_ones_refused():
    def keep(v):
        return config.coerce("heater_names", v, {"old": "Old"})
    assert keep({A: "  Van  ", B: ""}) == {A: "Van"}                       # blank: back to the Bluetooth name
    assert keep({A: "a\n“b”\x7f"}) == {A: "ab"}
    assert keep({A: "x" * 29 + " yz"}) == {A: "x" * 29}
    assert keep({A: 5, "": "x", B: None}) == {}
    assert len(keep({str(i): "n" for i in range(60)})) == 50
    for bad in (None, [], "Van", 3):
        assert keep(bad) == {"old": "Old"}


def test_names_survive_a_restart(tmp_path):
    p = tmp_path / "settings.json"
    config.save({**config.DEFAULTS, "heater_names": NAMES}, p)
    assert config.load(p)["heater_names"] == NAMES
    p.write_text('{"heater_names": ["Van"]}', encoding="utf-8")
    assert config.load(p)["heater_names"] == {}


def test_two_heaters_with_one_bluetooth_name_keep_their_own_records(two):
    c, t, api = two()
    go(c, A)
    c.set_tank(7.5)
    c.refill()
    c.usage.total_run_s, c.usage.soot_pct, c.usage.timers = 3600.0, 40.0, [{"on": 1}]
    go(c, B)
    assert c.usage.tank_l == 5.0 and c.usage.total_run_s < 60 and c.usage.soot_pct < 5 and not c.usage.timers
    c.set_tank(20.0)
    go(c, A)
    assert c.usage.tank_l == 7.5 and c.usage.total_run_s >= 3600 and c.usage.soot_pct >= 39 and c.usage.timers
    go(c, B)
    assert c.usage.tank_l == 20.0 and c.usage.total_run_s < 60


def test_renaming_one_heater_leaves_the_other_and_the_connection_alone(two):
    c, t, api = two()
    go(c, A)
    names = api.set_config({"heater_names": {A: "Boat", B: "Workshop"}})["heater_names"]
    assert names == {A: "Boat", B: "Workshop"}
    time.sleep(.3)
    assert t[A].connects == 1 and c.snapshot()["link"] == "connected"
    assert c.snapshot()["device"] == {"address": A, "name": SAME}           # what the heater calls itself stays as it was


def test_a_message_says_which_of_the_two_it_means(two):
    c, t, api = two()
    go(c, A)
    assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
    t[A].fail_connect = OSError("away")
    c._loop.call_soon_threadsafe(t[A].on_disconnect)
    assert wait_for(lambda: c.snapshot()["link"] == "reconnecting")
    res = c.connect(B, SAME)
    assert not res["ok"] and "“Van”" in res["error"] and "Workshop" not in res["error"] and t[B].connects == 0


def test_your_names_stay_out_of_what_you_share(two):
    c, t, api = two(heater_names={A: "Fred's van", B: "Workshop"})
    go(c, A)
    assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
    t[A].fail_connect = OSError("away")
    c._loop.call_soon_threadsafe(t[A].on_disconnect)
    assert wait_for(lambda: c.snapshot()["link"] == "reconnecting")
    c.connect(B, SAME)
    assert "Fred's van" in c.snapshot()["error"]
    log, report = api.log_text()["text"], api.support_report()["text"]
    assert "Cannot switch heaters. [heater] " in log and "Cannot switch heaters. [heater] " in report
    for text in (log, report, json.dumps(c.snapshot(0)["log"], ensure_ascii=False)):
        assert "Fred" not in text and "Workshop" not in text
