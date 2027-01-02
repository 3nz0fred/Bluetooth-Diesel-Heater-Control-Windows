"""A Turbo's ending must survive quick presses: Cancel, Switch, Disconnect or closing right after it."""
import asyncio
import threading
import time

import pytest

from heater_app.controller import HeaterController
from heater_app.program_store import ProgramStore
from heater_app.programs import START_TIMEOUT_S, ProgramEngine
from heater_app.protocols.aa import build
from heater_app.protocols.base import HeaterState
from tests.test_controller import CFG, wait_for
from tests.test_link_safety import ADDR, Heater, connected

B = "AA:BB:CC:DD:EE:02"


class Stuck(Heater):
    """One level 4 write takes `hold` seconds."""
    hold = 0.0

    async def write(self, uuid, data):
        if self.hold and bytes(data) == build(4, 4):
            hold, self.hold = self.hold, 0.0
            await asyncio.sleep(hold)
        await super().write(uuid, data)


@pytest.fixture
def rig(tmp_path):
    made = []

    def _make(a=None, **cfg):
        t = {ADDR: a or Heater(), B: Heater()}
        store = ProgramStore(tmp_path / "programme.json")
        c = HeaterController(dict(CFG, **cfg), transport_factory=lambda x: t[x], program_store=store)
        made.append(c)
        connected(c)
        time.sleep(.2)
        return c, t, store
    yield _make
    for c in made:
        c.shutdown()


def press(f, *args):
    th = threading.Thread(target=f, args=args)
    th.start()
    return th


@pytest.mark.parametrize("first,second", ((.1, .15), (.15, .2), (.2, .25), (.05, .05)))
@pytest.mark.parametrize("then,leave", (("cancel", "disconnect"), ("cancel", "shutdown"), ("switch", "disconnect"), ("switch", "switch")))
def test_leaving_straight_after_ending_a_turbo_puts_the_level_back(rig, then, leave, first, second):
    c, t, store = rig()
    presses = [press(c.turbo, 10)]
    time.sleep(first)
    presses.append(press(c.cancel_program) if then == "cancel" else press(c.connect, B, "B"))
    time.sleep(second)
    presses.append(press(c.connect, B, "B") if leave == "switch" else press(getattr(c, leave)))
    for th in presses:
        th.join(20)
    assert wait_for(lambda: t[ADDR].level == 5 and not t[ADDR].connected, 8)
    time.sleep(.5)
    assert t[ADDR].level == 5 and t[ADDR].on and store.load() is None


def test_an_old_reading_does_not_prove_a_restore_that_has_not_gone_out(rig):
    c, t, store = rig(Stuck())
    t[ADDR].hold = 1.0
    press(c.set_level, 4)                    # holds the queue, while readings still say 5
    time.sleep(.1)
    press(c.turbo, 10)
    time.sleep(.1)
    press(c.cancel_program)
    time.sleep(.5)
    assert c.programs.restore_owed()
    assert wait_for(lambda: build(4, 10) in t[ADDR].writes and t[ADDR].level == 5 and not c.programs.busy(), 8)


def test_a_turbo_whose_start_never_worked_puts_the_level_back():
    e = ProgramEngine(lambda: {})
    off = HeaterState(power_on=False, phase="standby", mode="level", set_level=5)
    assert e.start_turbo(off, 0.0, 10) == [("level", 10), ("power", True)]
    off.set_level = 10
    assert e.tick(off, START_TIMEOUT_S - 1) == []
    assert e.tick(off, START_TIMEOUT_S) == [("level", 5), ("power", False)]   # the stop last: a level can start some heaters
    assert e.active is None and e.tick(off, START_TIMEOUT_S + 1) == [] and not e.busy()


def test_an_off_reading_before_it_lights_does_not_prove_a_restore():
    e = ProgramEngine(lambda: {})
    off = HeaterState(power_on=False, phase="standby", mode="level", set_level=5)
    e.start_turbo(off, 0.0, 10)
    assert e.cancel(off, 1.0) == [("level", 5)]
    e.tick(off, 2.0)
    assert e.restore_owed()                                  # it may still be lighting
    lit = HeaterState(power_on=True, phase="ignition", mode="level", set_level=10)
    assert e.tick(lit, 3.0) == [] and e.tick(lit, 7.0) == [("level", 5)]
    lit.set_level = 5
    assert e.tick(lit, 8.0) == [] and not e.busy()


@pytest.mark.parametrize("second", (.3, .5, .7, .9))
@pytest.mark.parametrize("leave", ("disconnect", "reconnect"))
def test_cancelling_a_turbo_that_is_still_starting_puts_the_level_back(rig, leave, second):
    a = Heater()
    a.on = False
    c, t, store = rig(a)
    press(c.turbo, 10)
    time.sleep(.05)
    press(c.cancel_program)
    time.sleep(second)
    press(getattr(c, leave))
    time.sleep(1)
    assert wait_for(lambda: a.level == 5, 9)


@pytest.mark.parametrize("after", (.1, .3, .4))
def test_leaving_while_a_turbo_is_starting_lets_it_start(rig, after):
    a = Heater()
    a.on = False
    c, t, store = rig(a)
    th = press(c.turbo, 10)
    time.sleep(after)
    c.disconnect()
    th.join(8)
    assert a.on and a.level == 10 and store.load()["address"] == ADDR


def test_a_start_cut_short_by_the_link_puts_the_level_back(rig):
    class Drops(Heater):
        async def write(self, uuid, data):
            if bytes(data) == build(3, 1):
                self.connected = False
                self.on_disconnect()
            await super().write(uuid, data)

    a = Drops()
    a.on = False
    c, t, store = rig(a)
    assert not c.turbo(10)["ok"] and a.level == 10
    assert wait_for(lambda: c.snapshot()["fresh"]) and not a.on
    with c._lock:
        c.programs.active.started_at -= START_TIMEOUT_S
        c.programs._start_at = None
    assert wait_for(lambda: a.level == 5) and not a.on
    assert wait_for(lambda: store.load() is None)


def test_a_level_you_choose_forgets_the_saved_turbo_at_once(rig):
    c, t, store = rig()
    t[B].fail_connect = OSError("gone")
    assert c.turbo(10)["ok"] and wait_for(lambda: store.load())
    handle = c._handle_frame
    c._handle_frame = lambda d: None         # no reading gets through before the switch
    press(c.set_level, 3)
    assert wait_for(lambda: t[ADDR].level == 3)
    assert store.load() is None
    assert c.connect(B, "B")["ok"] and wait_for(lambda: c.snapshot()["link"] == "idle")
    c._handle_frame = handle
    connected(c)
    assert c.programs.active is None and t[ADDR].level == 3


def test_a_turbo_that_never_went_out_is_forgotten(rig):
    c, t, store = rig(Stuck())
    t[ADDR].hold = 30.0
    press(c.set_level, 4)
    time.sleep(.2)
    th = press(c.turbo, 10)
    time.sleep(.1)
    c.disconnect()
    th.join(8)
    assert build(4, 10) not in t[ADDR].writes and store.load() is None


def test_a_turbo_waiting_for_another_command_still_goes_out(rig):
    c, t, store = rig(Stuck())
    t[ADDR].hold = 1.0
    press(c.set_level, 4)
    time.sleep(.2)
    th = press(c.turbo, 10)
    time.sleep(.1)
    c.disconnect()
    th.join(8)
    assert t[ADDR].level == 10 and store.load()["address"] == ADDR


def test_a_turbo_that_never_went_out_keeps_an_earlier_ending(rig):
    """Turbo over a burn-off: only the new one's command is lost, the old one still has to end."""
    c, t, store = rig(Stuck())
    assert c.burn_off_now(10)["ok"] and wait_for(lambda: t[ADDR].level == 10 and store.load())
    with c._lock:
        before = c.programs.active.restore
    lock = c._cmd_lock
    asyncio.run_coroutine_threadsafe(lock.acquire(), c._loop).result(2)
    th = press(c.turbo, 10)
    time.sleep(.2)
    c.disconnect()
    th.join(8)
    saved = store.load()
    assert saved and saved["engine"]["active"]["restore"] == list(before)


def test_sleep_waits_for_a_cancel_that_is_on_its_way(rig):
    a = Heater()
    c, t, store = rig(a)
    assert c.turbo(10)["ok"] and wait_for(lambda: a.level == 10)
    write = a.write

    async def slow(u, d):
        await asyncio.sleep(.4)
        await write(u, d)
    a.write = slow
    press(c.cancel_program)
    time.sleep(.1)
    c.prepare_for_sleep()
    assert a.level == 5
