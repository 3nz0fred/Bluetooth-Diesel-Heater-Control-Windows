"""Your own name for each heater, and two heaters with the same Bluetooth name that must never be mixed up."""
import asyncio
import json
import threading
import time

import pytest

from heater_app import config
from heater_app.api import Api
from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from heater_app.protocols.aa import build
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


def test_a_known_heater_is_reached_without_searching_for_it(two):
    c, t, api = two()
    go(c, A)
    go(c, B)
    assert c.config["bluetooth_names"] == {B: SAME, A: SAME}
    assert api.connect(A)["ok"]                                            # by address alone, as Switch does
    assert wait_for(lambda: (s := c.snapshot())["fresh"] and s["device"] == {"address": A, "name": SAME})
    assert c.config["last_device_name"] == SAME


def test_bluetooth_names_survive_a_restart_and_an_unknown_one_is_the_address(two, tmp_path):
    p = tmp_path / "settings.json"
    config.save({**config.DEFAULTS, "bluetooth_names": {A: SAME}}, p)
    assert config.load(p)["bluetooth_names"] == {A: SAME}
    c, t, api = two()
    api.connect(B)
    assert wait_for(lambda: c.snapshot()["fresh"])
    assert c.snapshot()["device"]["name"] == B and B not in c.config["bluetooth_names"]


def test_switching_ends_turbo_on_the_heater_it_was_started_on(two):
    c, t, api = two()
    go(c, B)
    go(c, A)
    assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
    sent = len(t[B].writes)
    assert api.connect(B)["ok"]
    assert wait_for(lambda: (s := c.snapshot())["device"]["address"] == B and s["link"] == "connected" and s["fresh"], 15)
    assert t[A].level == 5 and t[A].on                                     # its own level again, and still heating
    assert c.programs.active is None and t[B].level == 5
    assert all(d[4] not in (3, 4) for d in t[B].writes[sent:] if len(d) > 4)     # no power or level command to the other


def test_a_heater_that_is_not_there_leaves_the_first_one_to_pick_again(two):
    c, t, api = two()
    go(c, A)
    t[B].fail_connect = OSError("away")
    api.connect(B)
    assert wait_for(lambda: c.snapshot()["link"] == "idle" and c.snapshot()["error"])
    t[B].fail_connect = None
    assert api.connect(A)["ok"] and wait_for(lambda: c.snapshot()["fresh"] and c.snapshot()["device"]["address"] == A)


class PinHeater(Heater):
    """Answers only when asked with its own PIN."""

    def __init__(self, pin):
        super().__init__()
        self.pin = pin

    async def write(self, uuid, data):
        d = bytes(data)
        self.silent = d != build(1, 0, self.pin)
        await super().write(uuid, build(1, 0) if not self.silent else d)
        self.writes[-1] = d


def pins(t, since=0):
    """The PINs this heater was asked with."""
    return {d[2] * 100 + d[3] for d in t.writes[since:] if d[:2] == b"\xaa\x55"}


def test_each_heater_is_asked_with_its_own_pin(two):
    c, t, api = two(pin=1111, heater_details={B: {"pin": 4321}})
    t.update({A: PinHeater(1111), B: PinHeater(4321)})
    go(c, A)
    go(c, B)
    go(c, A)
    assert pins(t[A]) == {1111} and pins(t[B]) == {4321}                    # without one of its own: the PIN set before


def test_a_pin_is_changed_for_one_heater_only(two):
    c, t, api = two()
    t[B] = PinHeater(4321)
    go(c, A)
    out = api.set_config({"pin": "4321", "low_fuel_pct": 20}, B)
    assert "notice" not in out and out["pin"] == 1234 and out["low_fuel_pct"] == 20     # the other one: no reconnect here
    assert out["heater_details"] == {B: {"pin": 4321}}
    n = len(t[B].writes)
    go(c, B)
    assert pins(t[B], n) == {4321}
    t[B].pin = 2222
    out = api.set_config({"pin": "2222"}, B)
    assert "reconnect" in out["notice"].lower() and out["heater_details"][B]["pin"] == 2222
    assert wait_for(lambda: 2222 in pins(t[B]))
    for bad in ("abc", "12345", None):
        assert api.set_config({"pin": bad}, A)["heater_details"] == {B: {"pin": 2222}}
    api.set_config({"pin": "1"}, "DEMO")                                    # the demo heater has nothing to keep
    assert c.config["heater_details"] == {B: {"pin": 2222}} and c.config["pin"] == 1234


def test_a_pin_the_heater_took_is_kept_for_that_heater(two):
    c, t, api = two(heater_details={B: {"pin": 7}})
    api._c = type("C", (), {"for_heater": lambda self, a, f: f(), "change_pin": lambda self, new: {"ok": True, "pin": int(new)},
                            "factory_reset": lambda self: {"ok": True, "pin": 1234}})()
    assert api.heater_action(A, "change_pin", ["4321"])["ok"]
    assert api._cfg["pin"] == 1234 and config.with_details(api._cfg, A)["pin"] == 4321 and config.with_details(api._cfg, B)["pin"] == 7
    assert api.heater_action(B, "factory_reset", [])["ok"] and config.with_details(api._cfg, B)["pin"] == 1234


def test_details_survive_a_restart_and_bad_ones_are_dropped(tmp_path):
    p = tmp_path / "settings.json"
    config.save({**config.DEFAULTS, "heater_details": {A: {"pin": 4321, "neo_password": 5, "mac_override": ""}}}, p)
    assert config.load(p)["heater_details"] == {A: {"pin": 4321, "neo_password": 5, "mac_override": ""}}

    def keep(v):
        return config.coerce("heater_details", v, {})
    assert keep({A: {"pin": "0042", "neo_password": -1, "theme": "dark"}, B: {"pin": "x"}, "": {"pin": 1}, "C": 5}) == {A: {"pin": 42}}
    assert keep([]) == {} and len(keep({str(i): {"pin": i} for i in range(60)})) == 50


def test_a_typed_address_stays_with_the_heater_it_was_typed_for(two):
    c, t, api = two(mac_override="11:22:33:44:55:66", last_device=A)
    assert config.with_details(c.config, A)["mac_override"] and not config.with_details(c.config, B)["mac_override"]
    go(c, B)
    assert config.with_details(c.config, A)["mac_override"] == "11:22:33:44:55:66"
    assert not config.with_details(c.config, B)["mac_override"] and not c.config["mac_override"]


def test_settings_are_for_the_heater_tried_last(two):
    c, t, api = two()
    assert c.snapshot()["details_for"] == ""
    go(c, A)
    assert c.snapshot()["details_for"] == A
    t[B].fail_connect = OSError("away")
    api.connect(B)
    assert wait_for(lambda: c.snapshot()["link"] == "idle" and c.snapshot()["error"])
    assert c.snapshot()["details_for"] == B                                 # where its PIN can be put right
    c2, *_ = two(last_device=A)
    assert c2.snapshot()["details_for"] == A


def test_the_demo_heater_works_whatever_pin_was_set(tmp_path):
    from heater_app.simulator import SimTransport
    c = HeaterController({**config.DEFAULTS, **CFG, "pin": 4321}, transport_factory=lambda a: SimTransport(time_scale=30))
    try:
        c.start_demo()
        assert wait_for(lambda: c.snapshot()["fresh"])
    finally:
        c.shutdown()


def moved(c, address):
    return wait_for(lambda: ((s := c.snapshot())["device"] or {}).get("address") == address and s["link"] == "connected" and s["fresh"], 15)


class Starting(Heater):
    """Told to start, but still reports that it is off."""

    @property
    def sample(self):
        now, self.on = self.on, False
        try:
            return Heater.sample.fget(self)
        finally:
            self.on = now

    @sample.setter
    def sample(self, _value):
        pass


def test_a_heater_only_just_told_to_start_is_stopped_before_you_can_leave(two):
    """It may still light, so its "off" is not believed straight away: the stop goes out and the app stays."""
    c, t, api = two()
    t[A] = Starting()
    t[A].on = False
    go(c, A)
    assert c.turbo(10)["ok"] and t[A].on
    assert api.connect(B)["ok"]
    assert wait_for(lambda: c.snapshot()["error"], 15) and not t[A].on
    assert "Van” may still be running. Try again in a moment." in c.snapshot()["error"]
    assert c.snapshot()["device"]["address"] == A and t[B].connects == 0
    c.programs._start_at -= 120                        # later: nothing came of the start
    assert wait_for(lambda: not c.programs.busy(), 15)
    assert api.connect(B)["ok"] and moved(c, B)


@pytest.mark.parametrize("kind", ["shutdown", "burn-off from off"])
def test_switching_turns_off_a_heater_that_was_about_to_stop(two, kind):
    """What the Switch question promises: "Van is turned off first"."""
    c, t, api = two(burn_off_on_stop=kind == "shutdown")
    t[A].on = kind == "shutdown"
    go(c, A)
    start = {"shutdown": c.stop_heater, "burn-off from off": c.burn_off_now}[kind]
    assert start()["ok"] and wait_for(lambda: t[A].on and t[A].level == 10)
    sent = len(t[B].writes)
    res = api.connect(B)
    assert res["ok"], res
    assert moved(c, B)
    assert not t[A].on and c.snapshot()["error"] is None
    assert t[B].on and all(d[4] not in (3, 4) for d in t[B].writes[sent:] if len(d) > 4)


def test_a_heater_that_ignores_its_stop_is_not_left(two):
    c, t, api = two(burn_off_on_stop=True)
    go(c, A)
    assert c.stop_heater()["ok"] and wait_for(lambda: t[A].level == 10)
    t[A].deaf = True
    assert api.connect(B)["ok"]
    assert wait_for(lambda: "may still be running" in (c.snapshot()["error"] or ""), 15)
    assert c.snapshot()["device"]["address"] == A and t[B].connects == 0
    t[A].deaf = False
    assert wait_for(lambda: not t[A].on, 15)                                # the stop is still being sent


def test_nothing_can_be_started_on_the_heater_you_are_leaving(two):
    c, t, api = two()
    go(c, A)
    assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
    t[A].deaf = True                                                        # slow to put its level back: the switch waits
    assert api.connect(B)["ok"] and wait_for(lambda: c.programs.restore_owed())
    for res in (c.turbo(10), c.burn_off_now(), c.power(True), c.set_level(9), c.prime_pump(True), c.cancel_program(), c.set_timers([])):
        assert not res["ok"] and "Switching" in res["error"], res
    assert c.programs.active is None
    assert c.stop_heater()["ok"]                                            # a stop always goes through
    t[A].deaf = False
    assert wait_for(lambda: not t[A].on, 15)
    assert wait_for(lambda: c.snapshot()["error"] or c.snapshot()["device"]["address"] == B, 15)
    assert wait_for(lambda: c.snapshot()["fresh"] and not c.programs.busy(), 15)
    assert c.power(True)["ok"] or "still responding" in c.power(True)["error"]   # the controls are back


def test_turbo_right_after_switching_never_leaves_the_old_heater_at_full_power(two):
    for wait in (0, .02, .1, .3):
        c, t, api = two()
        go(c, A)
        assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
        assert api.connect(B)["ok"]
        time.sleep(wait)
        c.turbo(10)
        assert moved(c, B) and t[A].level == 5, wait


class Slow(Heater):
    """Takes a moment to let go of its link, or to connect."""

    def __init__(self, closing=0.0, opening=0.0):
        super().__init__()
        self.closing, self.opening, self.busy_closing = closing, opening, False

    async def connect(self, *a, **k):
        await asyncio.sleep(self.opening)
        return await super().connect(*a, **k)

    async def disconnect(self):
        self.busy_closing = True
        try:
            await asyncio.sleep(self.closing)
        finally:
            self.busy_closing = False
        await super().disconnect()


def leave_slowly(c, heater):
    threading.Thread(target=c.disconnect).start()
    assert wait_for(lambda: heater.busy_closing)


def test_switching_while_disconnecting_keeps_the_turbo_that_still_has_to_end(two):
    c, t, api = two()
    t[A] = Slow(closing=1)
    go(c, A)
    assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
    leave_slowly(c, t[A])
    api.connect(B)
    assert wait_for(lambda: c.snapshot()["link"] == "idle" and "Van" in (c.snapshot()["error"] or ""), 15)
    assert c._program_store.load()["address"] == A and t[B].connects == 0
    go(c, A)
    assert c.programs.active.kind == "turbo"                               # picked up again, so it will end
    assert c.cancel_program()["ok"] and wait_for(lambda: t[A].level == 5)


def test_switching_while_disconnecting_leaves_the_next_heater_in_your_hands(two):
    c, t, api = two()
    t.update({A: Slow(closing=1), B: Slow(opening=1.5)})
    go(c, A)
    leave_slowly(c, t[A])
    assert api.connect(B)["ok"] and moved(c, B)
    time.sleep(1)
    assert c.snapshot()["device"]["address"] == B and c.snapshot()["link"] == "connected"
    t[B].connected = False
    c._loop.call_soon_threadsafe(t[B].on_disconnect)
    assert wait_for(lambda: t[B].connects == 2 and c.snapshot()["fresh"], 15)
    assert api.heater_action(B, "stop_heater", [])["ok"] and wait_for(lambda: not t[B].on)


def test_a_stop_pressed_while_switching_twice_still_reaches_the_first_heater(two):
    c, t, api = two()
    t[A] = Slow(closing=1)
    go(c, A)
    assert api.connect(B)["ok"] and wait_for(lambda: t[A].busy_closing)
    cancel = c._cancel_connect

    async def pressed_just_then():                     # as the second switch takes over from the first
        await cancel()
        c.programs.emergency_stop(time.monotonic())
    c._cancel_connect = pressed_just_then
    assert api.connect(B)["ok"]
    assert wait_for(lambda: not t[A].on, 15)
    assert c.snapshot()["device"]["address"] == A and t[A].connects == 2 and t[B].connects == 0


def test_a_heater_is_not_left_while_its_pin_is_being_changed(two):
    c, t, api = two()
    go(c, A)
    c._quiet = True
    res = api.connect(B)
    assert not res["ok"] and "PIN" in res["error"] and "Van" in res["error"]
    c._quiet = False
    old = c._proto
    go(c, B)
    n = len(t[B].writes)
    old.try_pin, old.pin_answer = lambda pin: [b"\x01old"], None
    with pytest.raises(RuntimeError, match="connection changed"):
        c._submit(c._ask_pin(old, 1234)).result(5)
    assert b"\x01old" not in [bytes(w) for w in t[B].writes[n:]]


def test_a_new_pin_saved_while_disconnecting_does_not_connect_again(two):
    c, t, api = two()
    t[A] = Slow(closing=1)
    go(c, A)
    leave_slowly(c, t[A])
    api.set_config({"pin": "4321"}, A)
    assert wait_for(lambda: c.snapshot()["link"] == "idle")
    time.sleep(1)
    assert c.snapshot()["link"] == "idle" and t[A].connects == 1
