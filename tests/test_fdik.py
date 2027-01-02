"""FDIK A5.0: replays the published captures (Menno000/fdik_heater) and the app's commands."""
import pytest

from heater_app.protocols import detect
from heater_app.protocols.base import uuid16
from heater_app.protocols.fdik import FDIKProtocol

H = bytes.fromhex
STANDBY = H("aa55bd00320cfa")          # captured: standby, 20 degrees, 12 V
ECHO = H("aa55dd000303e2")             # captured: level mode, level 3
TOGGLE = H("aa5503bb01be")


def report(kind, a, b, c):
    f = bytes((0xAA, 0x55, kind, a, b, c))
    return f + bytes((sum(f) & 0xFF,))


def test_captured_replies():
    p = FDIKProtocol()
    assert p.status_request() == H("aa5502cc00cd")
    assert p.parse(STANDBY) and p.parse(ECHO)
    s = p.state
    assert (s.phase, s.power_on, s.cabin_temp, s.voltage) == ("standby", False, 20, 12)
    assert (s.mode, s.set_level) == ("level", 3)
    assert not p.parse(H("aa55bd00320cfb"))                # wrong checksum
    assert not p.parse(report(0xDD, 0, 9, 3))              # no such level


def test_automatic_burn_waits_for_a_usable_level_on_stepped_heaters():
    p = FDIKProtocol()
    assert p.parse(report(0xBD, 1, 50, 12))
    assert p.parse(report(0xDD, 1, 22, 4))
    assert p.supports_programmes() and not p.can_auto_burn()
    assert p.parse(ECHO) and p.can_auto_burn()


def test_turbo_reaches_six_from_three_with_three_steps():
    from heater_app.controller import HeaterController
    from heater_app.programs import ProgramEngine
    p = FDIKProtocol()
    assert p.parse(report(0xBD, 1, 50, 12)) and p.parse(ECHO)
    actions = ProgramEngine(dict).start_turbo(p.state, 1, 5)
    assert HeaterController._frames_for(p, actions) == [H("aa5503bb02bf")] * 3


def test_modes_steps_and_target():
    p = FDIKProtocol()
    p.parse(report(0xBD, 1, 50, 12))
    p.parse(report(0xDD, 1, 22, 4))
    assert (p.state.mode, p.state.set_temp, p.state.phase) == ("temperature", 22, "running")
    assert p.cmd_mode("level") == [H("aa5503bb05c2")]
    assert p.cmd_temp(24) == [H("aa5503bb02bf")] * 2
    p.parse(report(0xDD, 0, 3, 3))
    assert p.cmd_mode("temperature") == [H("aa5503bb06c3")]
    assert p.cmd_level(1) == [H("aa5503bb03c0")] * 2
    assert p.capabilities().level_range == (1, 6)


def test_power_is_a_toggle_sent_only_when_it_is_needed():
    p = FDIKProtocol()
    with pytest.raises(ValueError):
        p.cmd_power(False)                                 # state unknown
    p.parse(STANDBY)
    assert p.cmd_power(False) == []
    assert p.cmd_power(True) == [TOGGLE]
    p.note_sending(TOGGLE)
    with pytest.raises(ValueError):
        p.cmd_power(True)                                  # never a second blind toggle
    p.parse(report(0xBD, 1, 50, 12))
    assert p.cmd_power(False) == [TOGGLE]
    p = FDIKProtocol()
    p.parse(report(0xBD, 2, 50, 12))
    assert p.cmd_power(False) == []                        # cooling down is already off
    with pytest.raises(ValueError):
        p.cmd_power(True)
    p.parse(report(0xBD, 0xFF, 50, 12))
    assert p.state.power_on is None and p.state.phase == "unknown"


def test_faults_clear_when_the_heater_stops_reporting_them():
    p = FDIKProtocol()
    p.parse(report(0xED, 10, 0, 0))
    assert (p.state.error_code, p.state.error_text) == (10, "Ignition failed")
    p.parse(STANDBY)
    assert p.state.error_code == 10
    for _ in range(5):
        p.parse(STANDBY)
    assert (p.state.error_code, p.state.error_text) == (0, "")


def test_detection():
    chars = {uuid16(0xFFF1): {"notify"}, uuid16(0xFFF2): {"write"}}
    assert [c[0] for c in detect.families_for_gatt(chars)] == ["ABBA", "HCALORY", "FDIK", "NEO", "HCALORY12"]
    assert detect.classify(STANDBY, None) == "FDIK"
    assert detect.classify(ECHO, None) is None             # an echo alone doesn't name the family
    assert isinstance(detect.make("FDIK", {}, None), FDIKProtocol)
    assert detect.probe_frames("FDIK", {}, None) == [H("aa5502cc00cd")] * 2
    assert detect.frame_length(STANDBY + ECHO, None) == 7


def test_a_second_press_waits_for_a_reading_taken_after_the_first(monkeypatch):
    """Stop, then no readings: the screen still says on, but the heater may be off, and another press would start it."""
    now = [1000.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    p = FDIKProtocol()
    p.parse(report(0xBD, 1, 50, 12))
    frame = p.cmd_power(False)[0]
    p.note_sending(frame)
    for silent in (7, 29):                                  # past the usual wait, with nothing heard
        now[0] = 1000.0 + silent
        assert p.toggle_waiting
        with pytest.raises(ValueError):
            p.cmd_power(False)
    now[0] = 1030.0
    p.parse(report(0xBD, 1, 50, 12))                        # heard from, and still on: the press was lost
    assert not p.toggle_waiting and p.cmd_power(False) == [frame]


def test_a_reading_from_just_after_the_press_does_not_count(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("time.monotonic", lambda: now[0])
    p = FDIKProtocol()
    p.parse(report(0xBD, 1, 50, 12))
    p.note_sending(p.cmd_power(False)[0])
    now[0] = 1000.5
    p.parse(report(0xBD, 1, 50, 12))                        # sent before the press took effect
    now[0] = 1008.0
    assert p.toggle_waiting
    p.parse(report(0xBD, 0, 50, 12))
    assert not p.toggle_waiting and p.cmd_power(False) == []
