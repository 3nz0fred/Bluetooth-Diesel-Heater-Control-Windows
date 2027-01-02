"""The demo heater offers the features of every heater family, so they can all be tried without one."""
import pytest

from heater_app.protocols import detect
from heater_app.simulator import CLEANING_S, PRIMING_S, SimHeater

NOON = 12 * 60


class Demo:
    """The demo protocol talking straight to the simulated heater, at a clock the test sets."""

    def __init__(self, cabin=11.5):
        self.now = [0, NOON]                      # weekday (Monday 0), minutes after midnight
        self.sim = SimHeater(cabin=cabin, clock=lambda: tuple(self.now))
        self.p = detect.make("DEMO", {}, None)
        self.p._clock = lambda: divmod(self.now[1], 60)
        self.after(0.1)

    def poll(self):
        for f in self.sim.handle(self.p.status_request()):
            assert self.p.frame_length(f[:6]) == len(f)
            self.p.parse(f)
        return self.p.state

    def send(self, frames):
        for f in frames:
            self.sim.handle(f)
        return self.poll()

    def after(self, seconds):
        self.sim.advance(seconds)
        return self.poll()

    def at(self, day, minutes):
        self.now[:] = [day, minutes]
        return self.after(1)


def test_offers_every_mode_and_priming_and_timers():
    caps = Demo().p.capabilities()
    assert caps.modes == ["level", "temperature", "ventilation", "boost", "start_stop", "cleaning"]
    assert caps.supports_priming and caps.timers.choose_days and caps.timers.modes == ["level", "temperature"]


def test_every_setting_reports_and_takes_a_value():
    d = Demo()
    for spec in d.p.capabilities().settings:
        if spec.kind == "action":
            d.send(d.p.cmd_setting(spec.key, 0))
            continue
        assert spec.key in d.p.state.settings, spec.key
        old = d.p.state.settings[spec.key]
        choices = [o[0] for o in spec.options] if spec.options else [0, 1] if spec.kind == "bool" else [spec.min, spec.max]
        assert old in choices or spec.kind == "int", spec.key
        new = next(c for c in choices if c != old)
        assert d.send(d.p.cmd_setting(spec.key, new)).settings[spec.key] == new, spec.key
        d.send(d.p.cmd_setting(spec.key, old))
    keys = {s.key for s in d.p.capabilities().settings}
    assert {"rf433", "startup_temp_diff", "shutdown_temp_diff", "high_altitude", "altitude_correction",
            "co_shutoff", "co_limit", "sound", "max_heat", "reset_fuel", "sync_clock"} <= keys
    assert not {"timer_start", "timer_duration", "timer_enabled"} & keys      # the timer card replaces them


def test_readings_follow_the_heater():
    d = Demo()
    info = d.poll().info
    assert (info["Fan speed"], info["Fuel pump"], info["Glow plug"]) == ("0 rpm", "0.0 Hz", "0.0 W")
    assert {"Intake temp", "Outlet temp", "Fuel level", "Fuel used", "Heater run time", "Ignitions", "Firmware",
            "Serial number", "Rated power", "Heater clock", "Part number"} <= set(info)
    d.send(d.p.cmd_power(True))
    assert float(d.after(6).info["Glow plug"].split()[0]) > 0
    s = d.after(30)
    assert s.phase == "running" and int(s.info["Fan speed"].split()[0]) > 1000 and s.info["Glow plug"] == "0.0 W"


def test_boost_only_while_running_and_ends_with_the_run():
    d = Demo()
    with pytest.raises(ValueError):
        d.p.cmd_mode("boost")
    d.send(d.p.cmd_power(True))
    d.after(30)
    assert d.send(d.p.cmd_mode("boost")).mode == "boost"
    d.send(d.p.cmd_power(False))
    s = d.after(60)
    assert (s.phase, s.mode, s.set_level) == ("standby", "level", 5)


def test_clean_out_runs_then_stops_by_itself():
    d = Demo()
    s = d.send(d.p.cmd_mode("cleaning"))
    assert (s.phase, s.mode, s.power_on) == ("cleaning", "cleaning", True)
    with pytest.raises(ValueError):
        d.p.cmd_mode("level")
    assert d.after(CLEANING_S).phase == "cooldown"
    s = d.after(60)
    assert (s.phase, s.mode) == ("standby", "level")


def test_automatic_start_stop_waits_for_the_room_to_cool():
    d = Demo(cabin=21.0)
    d.send(d.p.cmd_mode("start_stop"))
    s = d.send(d.p.cmd_temp(20) + d.p.cmd_power(True))
    assert (s.mode, s.set_temp) == ("start_stop", 20)
    d.sim.cabin = 26.0
    d.after(30)
    s = d.after(45)
    assert (s.phase, s.power_on) == ("waiting", True)
    d.sim.cabin = 10.0
    assert d.after(1).phase == "self_test"
    d.sim.cabin = 26.0
    d.after(80)
    assert d.send(d.p.cmd_power(False)).phase == "standby"


def test_fan_only_level_changes_the_fan_not_the_target():
    d = Demo()
    d.send(d.p.cmd_mode("ventilation"))
    slow = d.send(d.p.cmd_level(2)).info["Fan speed"]
    s = d.send(d.p.cmd_level(9))
    assert (s.set_level, s.set_temp) == (9, 22) and s.info["Fan speed"] != slow


def test_priming_counts_down_and_can_be_stopped():
    d = Demo()
    s = d.send(d.p.cmd_prime(True))
    assert (s.phase, s.priming_remaining_s, s.power_on) == ("priming", PRIMING_S, False)
    assert s.info["Fuel pump"] != "0.0 Hz"
    assert d.after(10).priming_remaining_s == PRIMING_S - 10
    s = d.send(d.p.cmd_prime(False))
    assert (s.phase, s.priming_remaining_s) == ("standby", None)
    d.send(d.p.cmd_prime(True))
    assert d.after(PRIMING_S + 1).phase == "standby"
    d.send(d.p.cmd_prime(True))
    assert d.send(d.p.cmd_power(False)).phase == "standby"        # the emergency stop


def _timer(**kw):
    return dict(dict(enabled=True, days=0b0000001, on=NOON + 5, off=NOON + 65, mode="temperature", value=25), **kw)


def test_a_timer_starts_and_stops_the_demo_heater():
    d = Demo()
    s = d.send(d.p.cmd_timers([_timer()]))
    assert len(s.timers) == 1 and s.timers[0].value == 25
    assert d.at(1, NOON + 5).phase == "standby"                   # Tuesday: not its day
    s = d.at(0, NOON + 5)
    assert (s.phase, s.mode, s.set_temp, s.remaining_min) == ("self_test", "temperature", 25, 60)
    d.after(30)
    s = d.at(0, NOON + 65)
    assert (s.phase, s.remaining_min) == ("cooldown", None)


def test_a_one_time_timer_switches_itself_off_and_bad_ones_are_refused():
    d = Demo()
    d.send(d.p.cmd_timers([_timer(days=0, mode="level", value=3)]))
    s = d.at(4, NOON + 5)
    assert (s.phase, s.set_level, s.timers[0].enabled) == ("self_test", 3, False)
    for bad in (_timer(value=60), _timer(mode="level", value=11), _timer(off=NOON + 5)):
        with pytest.raises(ValueError):
            d.p.cmd_timers([bad])


def test_a_real_aa_heater_never_gets_the_demo_commands():
    p = detect.make("AA", {}, None)
    with pytest.raises(ValueError):
        p.cmd_mode("cleaning")
    with pytest.raises(ValueError):
        p.cmd_prime(True)
    assert not p.capabilities().supports_priming and p.capabilities().timers is None


def test_the_automatic_clock_sync_waits_until_priming_ends():
    from test_controller import wait_for
    from heater_app.config import DEFAULTS
    from heater_app.controller import HeaterController

    c = HeaterController(dict(DEFAULTS, auto_sync_clock=False))
    synced = lambda: any("automatic clock sync" in e["note"] for e in c.log_entries())     # noqa: E731
    try:
        c.start_demo()
        assert wait_for(lambda: c.snapshot(0)["fresh"])
        assert c.prime_pump(True)["ok"]
        assert wait_for(lambda: c.snapshot(0)["state"]["phase"] == "priming")
        c.config["auto_sync_clock"] = True
        seq = c._status_seq
        assert wait_for(lambda: c._status_seq >= seq + 2)
        assert not synced()
        assert c.prime_pump(False)["ok"]
        assert wait_for(synced)
    finally:
        c.shutdown()


def test_the_demo_heater_works_whatever_pin_was_set():
    import time
    from heater_app import config
    from heater_app.controller import HeaterController
    from heater_app.simulator import SimTransport
    c = HeaterController({**config.DEFAULTS, "pin": 4321}, transport_factory=lambda a: SimTransport(time_scale=30))
    try:
        c.start_demo()
        end = time.monotonic() + 8
        while not c.snapshot()["fresh"] and time.monotonic() < end:
            time.sleep(0.05)
        assert c.snapshot()["fresh"]
        assert c.config["pin"] == 4321                # the PIN set for a real heater stays
    finally:
        c.shutdown()
