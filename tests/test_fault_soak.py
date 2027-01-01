"""Whole sessions over a link that fails at random, at ten times the real speed (the Android app has the same: FaultSoakTest.kt)."""
import asyncio
import random
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from heater_app.controller import HeaterController
from heater_app.protocols.aa import build
from heater_app.protocols.base import uuid16
from test_controller import AA55_SAMPLE, CFG, FakeTransport, wait_for

SEEDS = range(8)
BUTTON, POLL, UP, DOWN = (bytes.fromhex(h) for h in ("aa5503bb01be", "aa5502cc00cd", "aa5503bb02bf", "aa5503bb03c0"))


class FaultyHeater(FakeTransport):
    """Obeys, behind a link that refuses writes, never finishes them, carries them out though reported as failed, goes
    silent, and drops with no callback or two. fdik: one start/stop button, so a stray press does the opposite."""

    def __init__(self, fdik, rnd):
        super().__init__()
        self.fdik, self.rnd = fdik, rnd
        self.on, self.level = False, 3
        self.faults = self.may_start = self.mute = self.dead = False
        self.stray, self.met = 0, set()

    def hit(self, p, what):
        if self.faults and self.rnd.random() < p:
            self.met.add(what)
            return True
        return False

    async def connect(self, address, on_frame, on_disconnect):
        self.mute = self.dead = False
        if self.hit(0.3, "connect fails"):
            await asyncio.sleep(self.rnd.uniform(0.002, 0.4))
            raise OSError("unreachable")
        await super().connect(address, on_frame, on_disconnect)
        if self.hit(0.1, "drops while connecting"):
            self.lose()
        return {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}} if self.fdik else {uuid16(0xFFE1): {"write", "notify"}}

    async def start_notify(self, uuid):
        if self.hit(0.1, "subscribe never answers"):
            await asyncio.Event().wait()

    def lose(self, times=1):
        self.connected = False
        for _ in range(times):
            self.on_disconnect()

    async def write(self, uuid, data):
        if not self.connected:
            raise OSError("not connected")
        if self.dead:
            if self.rnd.random() < 0.5:
                await asyncio.Event().wait()
            raise OSError("write failed")
        if self.hit(0.04, "write refused"):
            raise OSError("write refused")
        for what, times in (("drop", 1), ("drop told twice", 2)):
            if self.hit(0.01, what):
                self.lose(times)
                raise OSError("not connected")
        if self.hit(0.01, "dies untold"):
            self.dead = True
            raise OSError("write failed")
        if self.hit(0.01, "goes silent"):
            self.mute = True
        self.obey(bytes(data))
        if self.hit(0.02, "done but reported failed"):
            raise OSError("write failed")
        if self.hit(0.01, "done but never finishes"):
            await asyncio.Event().wait()

    def turn(self, on):
        self.stray += on and not self.on and not self.may_start
        self.on = on

    def obey(self, d):
        from test_fdik import report
        if self.fdik:
            if d == BUTTON:
                self.turn(not self.on)
            elif d == POLL:
                self.answer(report(0xBD, int(self.on), 50, 12))
                self.answer(report(0xDD, 0, self.level, 3))
            elif d in (UP, DOWN):
                self.level = max(1, min(6, self.level + (1 if d == UP else -1)))
        elif d in (build(3, 1), build(3, 0)):
            self.turn(d == build(3, 1))
        elif d == build(1, 0):
            f = bytearray(AA55_SAMPLE)
            f[9] = self.level
            if not self.on:
                f[3] = f[5] = 0
            self.answer(bytes(f))
        elif d[4] == 4:
            self.level = d[5]

    def answer(self, frame):
        if not self.mute:
            late = self.rnd.uniform(0.02, 0.3) if self.hit(0.03, "late reading") else 0.002
            asyncio.get_running_loop().call_later(late, self.on_frame, frame)


@pytest.fixture
def sessions(monkeypatch):
    for name, v in {"controller.POWER_REVERSAL_S": .3, "controller.NOTIFY_TIMEOUT_S": .5, "controller.STATUS_WATCHDOG_S": 3.0,
                    "controller.QUIET_EMERGENCY_S": .5, "controller.STEP_CONFIRM_S": .5, "controller.MAX_RECONNECT_DELAY_S": 1.0,
                    "programs.EMERGENCY_RETRY_S": .1, "programs.EMERGENCY_WATCH_S": .8, "programs.FINISH_RETRY_S": .5,
                    "programs.START_SETTLE_S": .8, "protocols.abba.ToggleProtocol.TOGGLE_CONFIRM_S": .6}.items():
        monkeypatch.setattr("heater_app." + name, v)

    def run(body):
        def one(job):
            fdik, seed = job
            rnd = random.Random(seed)
            t = FaultyHeater(fdik, rnd)
            c = HeaterController(dict(CFG, poll_interval_s=0.1, write_timeout_s=0.5), transport_factory=lambda a: t)
            try:
                c.connect("AA:BB:CC:DD:EE:FF")
                ready = wait_for(lambda: c.snapshot()["fresh"] and c.snapshot()["state"]["set_level"] == 3
                                 and c.snapshot()["state"]["power_on"] is False, 20)
                wrong = body(c, t, rnd) if ready else "never connected"
                wrong = wrong or (f"{t.stray} starts nobody asked for" if t.stray else None)
                notes = [e["note"] for e in c.snapshot(0)["log"] if not e["note"].startswith("status")]
                return t.met, wrong and f"{'FDIK' if fdik else 'AA55'} seed {seed}: {wrong}\n  " + "\n  ".join(notes[-25:])
            finally:
                c.shutdown()

        jobs = [(fdik, seed) for fdik in (False, True) for seed in SEEDS]
        with ThreadPoolExecutor(len(jobs)) as pool:
            done = list(pool.map(one, jobs))
        bad = [w for _, w in done if w]
        assert not bad, "\n".join(bad)
        assert len(set().union(*(m for m, _ in done))) >= 9           # the faults really happened
    return run


def start(c, t):
    t.may_start = True
    try:
        return c.power(True)["ok"]
    finally:
        t.may_start = False


def settles(c, t):
    t.faults = False
    time.sleep(4)                        # a silent heater is only noticed after the watchdog's 3 s
    back = wait_for(lambda: c.snapshot()["link"] == "connected" and c.snapshot()["fresh"]
                    and c.snapshot()["program"]["emergency"] != "sending", 20)
    time.sleep(0.5)
    if not back:
        return f"never came back: {c.snapshot()['link']}, {c.snapshot()['program']}"
    return None if c.snapshot()["state"]["power_on"] == t.on else "shows the wrong power"


def test_only_the_user_starts_the_heater_and_the_link_always_comes_back(sessions):
    def body(c, t, rnd):
        t.faults = True
        for _ in range(10):
            what = rnd.randrange(5)
            if what < 2:
                start(c, t)
            elif what == 2:
                c.power(False)
            elif what == 3:
                c.set_level(rnd.randint(1, 6))
            time.sleep(rnd.uniform(0.01, 1.0))
        return settles(c, t)
    sessions(body)


def test_an_emergency_stop_always_ends_with_the_heater_off(sessions):
    def body(c, t, rnd):
        if not start(c, t):
            return "start refused"
        time.sleep(0.5)
        t.faults = True
        time.sleep(rnd.uniform(0, 4))
        c.emergency_stop()
        time.sleep(rnd.uniform(0, 4))
        return settles(c, t) or ("still on" if t.on else None)
    sessions(body)


def test_turbo_always_puts_the_level_back(sessions):
    def body(c, t, rnd):
        if not start(c, t):
            return "start refused"
        time.sleep(0.8)
        res = c.turbo(0.1)
        if not res["ok"]:
            return f"turbo refused: {res}"
        t.faults = True
        time.sleep(rnd.uniform(3, 10))
        wrong = settles(c, t)
        if wrong:
            return wrong
        if not wait_for(lambda: t.level == 3 and c.snapshot()["program"]["finishing"] is None, 20):
            return f"level {t.level}, {c.snapshot()['program']}"
        return None if t.on else "turned off"
    sessions(body)


def test_stop_pressed_again_while_the_readings_are_missing_does_not_start_the_heater(monkeypatch):
    monkeypatch.setattr("heater_app.protocols.abba.ToggleProtocol.TOGGLE_CONFIRM_S", .6)
    t = FaultyHeater(True, random.Random(1))
    t.on = True                                          # already heating
    c = HeaterController(dict(CFG, poll_interval_s=0.1), transport_factory=lambda a: t)
    try:
        c.connect("AA:BB:CC:DD:EE:FF")
        assert wait_for(lambda: c.snapshot()["fresh"] and c.snapshot()["state"]["power_on"], 20)
        t.mute = True                                    # it still obeys, but is no longer heard
        assert c.power(False)["ok"] and not t.on
        time.sleep(1)
        assert c.snapshot()["state"]["power_on"]         # the screen has not heard of it
        again = c.power(False)
        assert not t.on and t.stray == 0 and not again["ok"] and "confirm" in again["error"]
        t.mute = False
        assert wait_for(lambda: c.snapshot()["state"]["power_on"] is False)
    finally:
        c.shutdown()
