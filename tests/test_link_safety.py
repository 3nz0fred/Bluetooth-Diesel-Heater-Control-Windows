"""The link and the owed stop: what must hold when Bluetooth drops at the worst moment."""
import asyncio
import threading
import time

import pytest

from heater_app import config
from heater_app.api import Api
from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from heater_app.protocols.aa import build
from tests.test_controller import AA55_SAMPLE, CFG, FakeTransport, wait_for

ADDR = "AA:BB:CC:DD:EE:FF"
STOP = build(3, 0)


class Heater(FakeTransport):
    """An AA55 heater that obeys: power, level and mode change what it reports."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.on, self.level, self.deaf = True, 5, False
        self.closed = 0

    @property
    def sample(self):
        f = bytearray(AA55_SAMPLE)
        f[3], f[5], f[8], f[9] = (1, 3, 1, self.level) if self.on else (0, 0, 1, self.level)
        return bytes(f)

    @sample.setter
    def sample(self, _value):
        pass

    async def write(self, uuid, data):
        if not self.connected:
            raise OSError("not connected")
        await super().write(uuid, data)
        if self.deaf:
            return
        d = bytes(data)
        if d == STOP:
            self.on = False
        elif d == build(3, 1):
            self.on = True
        elif d[4] == 4:
            self.level = d[5]

    async def disconnect(self):
        self.closed += 1
        self.connected = False


@pytest.fixture
def ctrl(tmp_path):
    made = []

    def _make(t, **cfg):
        c = HeaterController(dict(CFG, **cfg), transport_factory=lambda a: t,
                             program_store=ProgramStore(tmp_path / "programme.json"))
        made.append(c)
        return c

    yield _make
    for c in made:
        c.shutdown()


def up(c, link="connected"):
    return wait_for(lambda: c.snapshot(0)["link"] == link)


def connected(c):
    c.connect(ADDR, "Heater")
    assert up(c) and wait_for(lambda: c.snapshot(0)["fresh"])


def drop(c, t, stay_down=True):
    if stay_down:
        t.fail_connect = OSError("gone")
    t.connected = False
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert up(c, "reconnecting")


# -- a stop that is still owed survives leaving ---------------------------------
OTHER = "AA:BB:CC:DD:EE:01"


def test_old_bridge_commands_cannot_target_the_next_heater():
    from heater_app.api import Api
    a, b = Heater(), Heater()
    c = HeaterController(dict(CFG), transport_factory=lambda addr: a if addr == ADDR else b)
    api = Api(c, c.config)
    try:
        connected(c)
        def switch_then_start():
            assert c.connect(OTHER, "Heater")["ok"]
            assert wait_for(lambda: c.snapshot()["device"]["address"] == OTHER and c.snapshot()["fresh"])
            return c.turbo(5)

        assert not c.for_heater(ADDR, switch_then_start)["ok"]
        for method, args in (("turbo", [5]), ("burn_off_now", []), ("power", [True]),
                             ("stop_heater", []), ("cancel_program", []), ("emergency_stop", []),
                             ("set_level", [10]), ("set_temp", [21]), ("prime_pump", [True])):
            assert not api.heater_action(ADDR, method, args)["ok"]
        assert not api.heater_action(None, "emergency_stop", [])["ok"]
        assert not api.heater_action(OTHER, "disconnect", [])["ok"]
        assert not c.programs.busy() and b.on and b.level == 5
        assert STOP not in b.writes and build(4, 10) not in b.writes
        assert api.heater_action(OTHER, "stop_heater", [])["ok"]
        assert STOP in b.writes and not b.on
    finally:
        c.shutdown()


def test_saved_figures_timers_and_credentials_cannot_follow_a_switch(tmp_path):
    from heater_app.api import Api
    a, b = Heater(), Heater()
    c = HeaterController(dict(CFG), transport_factory=lambda addr: a if addr == ADDR else b, usage_path=tmp_path / "usage.json")
    api = Api(c, c.config, save=lambda cfg: None)
    changed = {"ok": False, "error": "The heater changed. Check the current heater and try again."}
    figures = (("refill", [None]), ("add_fuel", [1]), ("set_tank", [20]), ("set_fuel_left", [1]), ("set_rates", [0.1, 0.4]),
               ("reset_run_total", []), ("reset_soot", []))
    try:
        connected(c)
        assert c.connect(OTHER, "Heater")["ok"]
        assert wait_for(lambda: c.snapshot()["device"]["address"] == OTHER and c.snapshot()["fresh"])
        before, sent = c.snapshot()["usage"]["tank_l"], len(b.writes)
        for method, args in figures + (("set_timers", [[]]), ("scene", ["run", 1]), ("change_pin", ["4321"]), ("factory_reset", [])):
            assert api.heater_action(ADDR, method, args) == changed, method
        assert c.snapshot()["usage"]["tank_l"] == before
        for method, args in figures:
            assert api.heater_action(OTHER, method, args)["ok"], method
        c.disconnect()
        assert api.heater_action(None, "set_tank", [12])["ok"]          # the last heater's figures stay open to change
        assert api.heater_action(ADDR, "set_tank", [15]) == changed
        assert c.usage.tank_l == 12
        assert not api.heater_action(None, "factory_reset", [])["ok"]
    finally:
        c.shutdown()


def test_automatic_burn_settings_do_not_follow_same_name_heater():
    a, b = Heater(), Heater()
    b.on = False
    cfg = dict(CFG, last_device=ADDR, burn_off_on_start=True, burn_off_on_stop=True)
    saved = {}
    c = HeaterController(cfg, transport_factory=lambda addr: a if addr == ADDR else b,
                         save_config=saved.update)
    try:
        connected(c)
        assert cfg["burn_off_on_start"] and cfg["burn_off_on_stop"]
        assert c.connect(OTHER, "Heater")["ok"]
        assert wait_for(lambda: c.snapshot()["device"]["address"] == OTHER and c.snapshot()["fresh"])
        assert wait_for(lambda: c.snapshot()["state"]["phase"] == "standby")
        time.sleep(1.3)
        b.on = True
        assert wait_for(lambda: c.snapshot()["state"]["phase"] == "running")
        time.sleep(0.5)
        assert build(4, 10) not in b.writes
        assert c.stop_heater()["ok"]
        assert STOP in b.writes and build(4, 10) not in b.writes
        assert saved["last_device"] == OTHER
        assert not saved["burn_off_on_start"] and not saved["burn_off_on_stop"]
    finally:
        c.shutdown()


def test_pending_restore_survives_disconnect_until_original_confirms(tmp_path):
    a, b = Heater(), Heater()
    store = ProgramStore(tmp_path / "programme.json")
    c = HeaterController(dict(CFG), transport_factory=lambda addr: a if addr == ADDR else b,
                         program_store=store)
    try:
        connected(c)
        assert c.turbo(5)["ok"]
        assert wait_for(lambda: c.snapshot()["state"]["set_level"] == 10)
        drop(c, a)
        assert not c.connect(OTHER, "Heater")["ok"]
        assert not b.writes
        a.fail_connect = None
        assert up(c) and wait_for(lambda: c.snapshot()["fresh"])
        a.deaf = True
        assert c.cancel_program()["ok"]
        assert build(4, 5) in a.writes
        assert not c.connect(OTHER, "Heater")["ok"]
        assert c.disconnect()["ok"]
        assert not c.connect(OTHER, "Heater")["ok"]
        assert store.load()["address"] == ADDR and not b.writes
        a.deaf = False
        connected(c)
        assert wait_for(lambda: a.level == 5 and not c.programs.busy(), 12)
        assert c.connect(OTHER, "Heater")["ok"]
        assert wait_for(lambda: c.snapshot()["device"]["address"] == OTHER and c.snapshot()["fresh"])
        assert build(4, 5) not in b.writes
    finally:
        c.shutdown()


def test_emergency_during_switch_keeps_original_target(tmp_path):
    a, b = Heater(), Heater()
    closing = asyncio.Event()
    close = a.disconnect

    async def slow_close():
        closing.set()
        await asyncio.sleep(0.6)
        await close()

    a.disconnect = slow_close
    c = HeaterController(dict(CFG), transport_factory=lambda addr: a if addr == ADDR else b,
                         program_store=ProgramStore(tmp_path / "programme.json"))
    try:
        connected(c)
        c.connect(OTHER, "Heater")
        assert wait_for(closing.is_set)
        c.emergency_stop()
        assert wait_for(lambda: not a.on or b.connected, 10)
        assert not a.on and STOP in a.writes
        assert not b.writes and c.snapshot()["device"]["address"] == ADDR
    finally:
        c.shutdown()


@pytest.mark.parametrize("kind", ["stop", "emergency", "shutdown"])
def test_pending_stop_blocks_switch_until_original_confirms(tmp_path, kind):
    a, b = Heater(), Heater()
    store = ProgramStore(tmp_path / "programme.json")
    c = HeaterController(dict(CFG, burn_off_on_stop=kind == "shutdown"),
                         transport_factory=lambda addr: a if addr == ADDR else b,
                         program_store=store)
    try:
        connected(c)
        if kind == "emergency":
            drop(c, a)
            assert c.emergency_stop()["queued"]
        else:
            a.deaf = kind == "stop"
            assert c.stop_heater()["ok"]
            if kind == "shutdown":
                assert wait_for(lambda: a.level == 10)
                drop(c, a)
        result = c.connect(OTHER, "Heater")
        if result["ok"]:
            wait_for(lambda: c.snapshot()["device"]["address"] == OTHER and c.snapshot()["fresh"])
            pytest.fail(f"switch accepted, device={c.snapshot()['device']}, saved={store.load() is not None}, "
                        f"original running={a.on}, stop sent to other={STOP in b.writes}")
        assert not result["ok"] and "may still be running" in result["error"]
        assert c.snapshot()["device"]["address"] == ADDR
        assert store.load()["address"] == ADDR and not b.writes
        a.deaf = False
        a.fail_connect = None
        assert up(c) and wait_for(lambda: c.snapshot()["fresh"])
        if kind == "shutdown":
            assert c.stop_heater(True)["ok"]
        assert wait_for(lambda: not a.on and not c.programs.busy(), 15)
        assert STOP in a.writes
        assert c.connect(OTHER, "Heater")["ok"]
        assert wait_for(lambda: c.snapshot()["device"]["address"] == OTHER and c.snapshot()["fresh"])
        assert b.on and STOP not in b.writes
    finally:
        c.shutdown()


def test_disconnected_stop_survives_switch_attempt_and_restart(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    t.deaf = True
    assert c.stop_heater()["ok"]
    c.disconnect()
    assert not c.connect(OTHER, "Heater")["ok"]
    c.shutdown()
    t.deaf = False
    resumed = ctrl(t)
    assert resumed.resume_saved()
    assert wait_for(lambda: not t.on, 10)


def test_shutdown_burn_off_is_still_ended_after_closing_with_the_link_down(ctrl):
    t = Heater()
    c = ctrl(t, burn_off_on_stop=True)
    connected(c)
    assert c.stop_heater()["ok"]
    assert wait_for(lambda: t.level == 10)
    drop(c, t)
    c.disconnect()
    t.fail_connect = None
    c2 = ctrl(t, burn_off_on_stop=True)
    assert c2.resume_saved()
    assert wait_for(lambda: c2.snapshot(0)["fresh"])
    assert c2.programs.active.kind == "shutdown"   # still has its stop to send
    c2.stop_heater(True)
    assert wait_for(lambda: not t.on)


def test_queued_emergency_stop_is_sent_by_the_next_session(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    drop(c, t)
    assert c.emergency_stop().get("queued")
    c.disconnect()
    assert t.on
    t.fail_connect = None
    c2 = ctrl(t)
    assert c2.resume_saved()
    assert wait_for(lambda: not t.on)


def test_lost_stop_is_kept_when_closing_before_the_heater_confirms(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    t.deaf = True
    c.stop_heater()
    c.disconnect()
    assert t.on
    t.deaf = False
    c2 = ctrl(t)
    assert c2.resume_saved()
    assert wait_for(lambda: not t.on, 8)


def test_leaving_with_an_unconfirmed_stop_says_so(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    drop(c, t)
    c.emergency_stop()
    c.disconnect()
    assert "may still be running" in (c.snapshot(0)["error"] or "")


def test_confirmed_stop_leaves_nothing_saved(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    c.stop_heater()
    assert wait_for(lambda: not t.on)
    c.disconnect()
    assert ctrl(t).resume_saved() is False


def _failed_ending(ctrl, t):
    """A turbo whose ending the heater never took; the app was then closed."""
    c = ctrl(t)
    connected(c)
    assert c.turbo(15)["ok"] and wait_for(lambda: t.level == 10)
    t.deaf = True
    c.cancel_program()
    with c._lock:
        c.programs._finishing["state"] = "failed"
    assert wait_for(lambda: c._program_store._mem and c._program_store._mem["engine"]["_finishing"]["state"] == "failed")
    c.shutdown()
    t.deaf = False


def test_a_failed_ending_is_tried_again_by_the_next_session(ctrl):
    t = Heater()
    _failed_ending(ctrl, t)
    c = ctrl(t)
    assert c.resume_saved()
    assert wait_for(lambda: t.level == 5, 8)
    assert "Picked up" in c.snapshot(0)["notice"]


def test_a_failed_ending_from_long_ago_is_left_alone_and_the_user_is_told(ctrl):
    t = Heater()
    _failed_ending(ctrl, t)
    c = ctrl(t)
    c._program_store._mem = dict(c._program_store.load(), saved_at_wall=time.time() - 31 * 60)
    assert c.resume_saved() is False
    assert "30 minutes" in c.snapshot(0)["notice"] and t.level == 10


def test_a_programme_too_old_to_resume_is_reported(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    assert c.turbo(15)["ok"]
    assert wait_for(lambda: c._program_store._mem)
    old = dict(c._program_store._mem, saved_at_wall=time.time() - 13 * 3600)
    c2 = ctrl(t)
    c2._program_store._mem = old
    assert c2.resume_saved() is False and "12 hours" in c2.snapshot(0)["notice"]
    c3 = ctrl(t)
    c3._program_store._mem = dict(old, saved_at_wall=time.time(), version=99)
    assert c3.resume_saved() is False and "different version" in c3.snapshot(0)["notice"]
    assert ctrl(t).snapshot(0)["notice"] is None


# -- emergency stop ---------------------------------------------------------------
def test_emergency_stop_is_resent_when_the_heater_goes_quiet(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    t.deaf = t.silent = True
    assert c.emergency_stop()["ok"]
    assert wait_for(lambda: t.writes.count(STOP) >= 3, 6)


def test_emergency_stop_forces_a_reconnect_when_nothing_answers(ctrl):
    t = Heater()
    c = ctrl(t)
    connected(c)
    t.deaf = t.silent = True
    n = t.connects
    c.emergency_stop()
    assert wait_for(lambda: t.connects > n, 10)


def test_emergency_stop_is_queued_while_connecting(ctrl):
    t = Heater(connect_delay=0.6)
    c = ctrl(t)
    c.connect(ADDR, "Heater")
    assert up(c, "connecting")
    assert c.emergency_stop().get("queued")
    assert wait_for(lambda: not t.on)


# -- the link ----------------------------------------------------------------------
def test_silent_link_is_closed_before_reconnecting(ctrl, monkeypatch):
    """bleak fires its disconnect callback half way through closing: that must not abort the close."""
    class SlowClose(Heater):
        finished = 0

        async def disconnect(self):
            was, self.connected = self.connected, False
            if was and self.on_disconnect:
                self.on_disconnect()
            await asyncio.sleep(0.1)
            self.finished += 1

    t = SlowClose()
    c = ctrl(t)
    connected(c)
    t.fail_writes = True
    assert up(c, "reconnecting")
    t.fail_writes = False
    assert up(c)
    assert t.finished >= 1


def test_drop_while_identifying_the_heater_recovers(ctrl):
    t = Heater()
    t.silent = True
    c = ctrl(t)
    c.connect(ADDR, "Heater")
    assert up(c, "detecting")
    time.sleep(0.2)
    t.silent = False
    t.connected = False
    c._loop.call_soon_threadsafe(t.on_disconnect)
    assert wait_for(lambda: c.snapshot(0)["link"] == "connected" and c.snapshot(0)["family"] == "AA55", 6)
    n = len(t.writes)
    assert wait_for(lambda: len(t.writes) > n + 3)


def test_late_first_reply_still_identifies_the_heater(ctrl, monkeypatch):
    monkeypatch.setattr("heater_app.controller.DETECT_WAIT_S", 0.3)
    t = Heater()
    t.silent = True
    c = ctrl(t)
    c.connect(ADDR, "Heater")
    assert up(c, "detecting")
    time.sleep(0.55)           # by now another family is being tried
    c._loop.call_soon_threadsafe(t.on_frame, t.sample)
    t.silent = False
    assert wait_for(lambda: c.snapshot(0)["family"] == "AA55", 4)


def test_automatic_connect_keeps_trying(ctrl):
    t = Heater(fail_connect=OSError("not found"))
    c = ctrl(t)
    c.connect(ADDR, "Heater", retry=True)
    assert wait_for(lambda: t.connects >= 3)
    t.fail_connect = None
    assert up(c)


def test_automatic_connect_can_be_cancelled(ctrl):
    t = Heater(fail_connect=OSError("not found"))
    c = ctrl(t)
    c.connect(ADDR, "Heater", retry=True)
    assert wait_for(lambda: t.connects >= 2)
    c.disconnect()
    n = t.connects
    time.sleep(0.4)
    assert t.connects == n and c.snapshot(0)["link"] == "idle"


def test_flapping_link_backs_off(ctrl):
    class Flapping(Heater):
        async def connect(self, *a):
            r = await super().connect(*a)
            asyncio.get_running_loop().call_later(0.05, self.on_disconnect)
            return r
    t = Heater()
    c = ctrl(t, reconnect_min_s=0.2)
    connected(c)
    t.__class__ = Flapping
    c._loop.call_soon_threadsafe(t.on_disconnect)
    time.sleep(3)
    assert t.connects <= 6


# -- the screen always hears about it -----------------------------------------------
@pytest.mark.parametrize("log", [True, False])
def test_link_changes_reach_a_polling_screen(ctrl, log):
    t = Heater()
    c = ctrl(t, diagnostics_log=log)
    seen = {}

    def poll():
        s = c.snapshot(seen.get("seq", 0))
        if not s.get("unchanged"):
            seen.update(s)
        return seen

    c.connect(ADDR, "Heater")
    assert wait_for(lambda: poll()["link"] == "connected" and poll()["fresh"])
    drop(c, t)
    assert wait_for(lambda: poll()["link"] == "reconnecting" and not poll()["fresh"], 1)
    c.disconnect()
    assert wait_for(lambda: poll()["link"] == "idle", 1)


def test_cleared_error_reaches_a_polling_screen(ctrl):
    c = ctrl(Heater())
    c._set_error("boom")
    seq = c.snapshot(0)["seq"]
    c.clear_error()
    s = c.snapshot(seq)
    assert not s.get("unchanged") and s["error"] is None


def test_shutdown_leaves_no_pending_tasks(ctrl, recwarn):
    t = Heater()
    c = ctrl(t)
    connected(c)
    c.turbo(30)
    c.shutdown()
    assert not [x for x in asyncio.all_tasks(c._loop) if not x.done()]
    assert c._loop.is_closed()
    c.shutdown()  # a second cleanup must not submit work to the closed loop


A, B = "AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"


class Slow(Heater):
    """Takes a moment to let go of its link, and to connect."""

    def __init__(self):
        super().__init__()
        self.closing = False

    async def connect(self, *a, **k):
        await asyncio.sleep(1.5)
        return await super().connect(*a, **k)

    async def disconnect(self):
        self.closing = True
        try:
            await asyncio.sleep(1)
        finally:
            self.closing = False
        await super().disconnect()


@pytest.fixture
def leaving(tmp_path):
    """Connected to A, with a disconnect that is still closing the link."""
    made = []

    def _run(turbo):
        t = {A: Slow(), B: Slow()}
        conf = {**config.DEFAULTS, **CFG}
        c = HeaterController(conf, transport_factory=lambda a: t[a], usage_path=tmp_path / "usage.json",
                             program_store=ProgramStore(tmp_path / "programme.json"))
        made.append(c)
        assert c.connect(A, "BYD-1")["ok"] and wait_for(lambda: c.snapshot()["fresh"], 15)
        if turbo:
            assert c.turbo(10)["ok"] and wait_for(lambda: t[A].level == 10)
        threading.Thread(target=c.disconnect).start()
        assert wait_for(lambda: t[A].closing)
        return c, t, Api(c, conf, save=lambda d: None, export_dir=tmp_path)
    yield _run
    for c in made:
        c.shutdown()


def owned(c, address):
    return wait_for(lambda: (s := c.snapshot())["link"] == "connected" and s["fresh"]
                    and (s["device"] or {}).get("address") == address, 15)


@pytest.mark.parametrize("turbo", (False, True))
def test_new_details_saved_while_disconnecting_do_not_connect_again(leaving, turbo):
    c, t, api = leaving(turbo)
    api.set_config({"neo_password": "112233"})
    assert wait_for(lambda: c.snapshot()["link"] == "idle")
    time.sleep(2)
    assert c.snapshot()["link"] == "idle" and not t[A].connected
    assert bool(c._program_store.load()) == turbo          # a Turbo is still saved, so it ends on the next connect


@pytest.mark.parametrize("turbo", (False, True))
def test_connecting_again_while_disconnecting_keeps_the_heater_and_its_turbo(leaving, turbo):
    c, t, api = leaving(turbo)
    assert api.connect(A, "BYD-1")["ok"] and wait_for(lambda: not t[A].connected) and owned(c, A)
    time.sleep(.5)
    assert c.snapshot()["device"]["address"] == A
    t[A].connected = False
    c._loop.call_soon_threadsafe(t[A].on_disconnect)
    assert wait_for(lambda: not c.snapshot()["fresh"]) and owned(c, A)     # a dropped link is repaired
    if turbo:
        assert c._program_store.load()["address"] == A
        assert c.cancel_program()["ok"] and wait_for(lambda: t[A].level == 5)
    assert c.stop_heater()["ok"] and wait_for(lambda: not t[A].on)


def test_picking_another_heater_while_disconnecting_keeps_the_turbo_that_still_has_to_end(leaving):
    c, t, api = leaving(True)
    api.connect(B, "BYD-1")
    assert wait_for(lambda: c.snapshot()["link"] == "idle" and c.snapshot()["error"])
    time.sleep(1)
    assert c._program_store.load()["address"] == A and not t[B].connected


def test_picking_another_heater_while_disconnecting_leaves_it_in_your_hands(leaving):
    c, t, api = leaving(False)
    assert api.connect(B, "BYD-1")["ok"] and owned(c, B)
    time.sleep(.5)
    assert c.snapshot()["device"]["address"] == B
    assert c.stop_heater()["ok"] and wait_for(lambda: not t[B].on)


@pytest.mark.parametrize("leave", ("disconnect", "shutdown"))
def test_leaving_just_after_pressing_turbo_keeps_its_ending(tmp_path, leave):
    t = Heater()
    store = ProgramStore(tmp_path / "programme.json")
    c = HeaterController(dict(CFG), transport_factory=lambda a: t, program_store=store)
    try:
        connected(c)
        pressed = threading.Thread(target=c.turbo, args=(10,))
        pressed.start()
        assert wait_for(lambda: t.level == 10) and pressed.is_alive()
        getattr(c, leave)()
        pressed.join(5)
        assert t.level == 10 and store.load()["address"] == ADDR
    finally:
        c.shutdown()
    again = HeaterController(dict(CFG), transport_factory=lambda a: t, program_store=store)
    try:
        connected(again)
        assert again.cancel_program()["ok"] and wait_for(lambda: t.level == 5)
    finally:
        again.shutdown()
