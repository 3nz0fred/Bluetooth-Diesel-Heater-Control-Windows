"""HeaterCC and FDIK have one button for start and stop, so a second Stop must never start the heater (twin of OneButtonStopTest.kt)."""
import asyncio
import time

import pytest

from heater_app.controller import HeaterController
from heater_app.protocols.abba import build as abba
from heater_app.protocols.base import uuid16
from test_controller import CFG, FakeTransport, wait_for
from test_fdik import TOGGLE, report

BUTTON = {"ABBA": abba(0xBB, 0xA1), "FDIK": TOGGLE}
POLL = {"ABBA": abba(0xCC, 0), "FDIK": bytes.fromhex("aa5502cc00cd")}


class OneButton(FakeTransport):
    """Heating, and obeys every press. mute: its readings no longer arrive. lose: presses that never reach it."""

    def __init__(self, family):
        super().__init__()
        self.family, self.on, self.mute, self.lose, self.starts = family, True, False, 0, 0

    async def connect(self, address, on_frame, on_disconnect):
        await super().connect(address, on_frame, on_disconnect)
        return {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}

    async def write(self, uuid, data):
        self.writes.append(bytes(data))
        if bytes(data) == BUTTON[self.family]:
            if self.lose:
                self.lose -= 1
                return
            self.on = not self.on
            self.starts += self.on
        elif bytes(data) == POLL[self.family] and not self.mute:
            if self.family == "FDIK":
                frame = report(0xBD, int(self.on), 50, 12)
            else:
                frame = bytes.fromhex(f"abba11cc{int(self.on):02x}000700010c002e02bc000104d2000000")
            asyncio.get_running_loop().call_later(0.002, self.on_frame, frame)


@pytest.fixture(params=["ABBA", "FDIK"])
def heating(request, monkeypatch):
    monkeypatch.setattr("heater_app.protocols.abba.ToggleProtocol.TOGGLE_CONFIRM_S", .6)      # ten times the real speed
    t = OneButton(request.param)
    c = HeaterController(dict(CFG, poll_interval_s=0.1), transport_factory=lambda a: t)
    c.connect("AA:BB:CC:DD:EE:FF")
    try:
        assert wait_for(lambda: (s := c.snapshot())["fresh"] and s["state"]["power_on"], 20)
        yield c, t
    finally:
        c.shutdown()


@pytest.mark.parametrize("again", [lambda c: c.power(False), lambda c: c.stop_heater(), lambda c: c.emergency_stop()],
                         ids=["off", "stop", "emergency"])
def test_stop_pressed_again_with_no_readings_does_not_start_the_heater(heating, again):
    c, t = heating
    t.mute = True                                        # it still obeys, but is no longer heard
    assert c.power(False)["ok"] and not t.on
    time.sleep(1)                                        # well past the usual wait
    assert c.snapshot()["state"]["power_on"]             # the screen has not heard of it
    again(c)
    time.sleep(.5)
    assert not t.on and t.starts == 0
    t.mute = False
    assert wait_for(lambda: (s := c.snapshot())["fresh"] and s["state"]["power_on"] is False, 20)
    assert not t.on and t.starts == 0


def test_a_stop_that_got_lost_can_be_pressed_again(heating):
    c, t = heating
    t.lose = 1
    assert c.power(False)["ok"] and t.on
    time.sleep(1)                                        # readings keep saying it is still on
    assert c.power(False)["ok"]
    assert wait_for(lambda: c.snapshot()["state"]["power_on"] is False)
    assert not t.on and t.starts == 0
