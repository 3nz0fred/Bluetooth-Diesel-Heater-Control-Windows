import os

import pytest

from heater_app.protocols.abba import ABBAProtocol, build

H = bytes.fromhex
S1 = H("abba11cc01000700010c002e02bc000104d2000000")
S2 = H("abba11cc06ff2a00010c002d012c00010000000000")


def test_status_request():
    assert ABBAProtocol().status_request() == H("baab04cc00000035")


def test_parse_samples():
    p = ABBAProtocol()
    assert p.parse(S1) is True
    s = p.state
    assert s.phase == "running" and s.power_on is True
    assert s.mode == "level" and s.set_level == 7
    assert s.voltage == 12
    assert s.cabin_temp == 16
    assert s.case_temp == 700
    assert s.altitude == 1234
    assert s.settings["auto_start_stop"] == 1
    assert s.settings["high_altitude"] == 1
    assert s.error_code == 0

    assert p.parse(S2) is True
    assert p.state.phase == "standby" and p.state.power_on is False
    assert p.state.error_code == 42
    assert p.state.error_text == "Unknown fault (code 42)"
    assert p.state.mode == "level"  # unchanged when the mode byte carries an error


def test_level_steps():
    p = ABBAProtocol()
    p.parse(S1)
    p.state.set_level = 3
    assert p.cmd_level(5) == [build(0xBB, 0xA2)] * 2
    assert p.cmd_level(1) == [build(0xBB, 0xA3)] * 2


def test_power_is_a_toggle_only_when_needed():
    p = ABBAProtocol()
    p.parse(S1)  # heating
    assert p.cmd_power(True) == []
    assert p.cmd_power(False) == [build(0xBB, 0xA1)]


def test_power_toggle_refused_when_state_unknown_or_in_flight():
    p = ABBAProtocol()
    with pytest.raises(ValueError):
        p.cmd_power(False)                     # unknown state: a toggle could do the opposite
    p.parse(S1)                                # heating
    assert p.cmd_power(False) == [build(0xBB, 0xA1)]
    with pytest.raises(ValueError):
        p.cmd_power(False)                     # previous toggle not confirmed yet
    p.parse(S2)                                # standby: confirmed off
    assert p.cmd_power(True) == [build(0xBB, 0xA1)]


def test_fan_only_tracks_phase_not_mode_byte():
    vent = bytearray(S1)
    vent[4] = 4                                 # status 4 = ventilation; mode byte still says level
    p = ABBAProtocol()
    p.parse(bytes(vent))
    assert p.state.phase == "ventilation" and p.state.mode == "ventilation"
    assert p.cmd_mode("ventilation") == []      # A4 is a toggle: don't send it again
    p.parse(S2)                                 # standby
    assert p.cmd_mode("ventilation") == [build(0xBB, 0xA4)]


def test_temperature_mode_and_set():
    p = ABBAProtocol()
    p.parse(S1)  # level mode
    assert p.cmd_temp(22) == [build(0xBB, 0xAD), build(0xDB, 22)]
    assert p.cmd_temp(99)[-1] == build(0xDB, 36)


def test_setting_toggles():
    p = ABBAProtocol()
    p.parse(S1)
    assert p.cmd_setting("temp_unit", 1) == [build(0xBB, 0xA8)]
    assert p.cmd_setting("auto_start_stop", 1) == []          # already on
    assert p.cmd_setting("high_altitude", 0) == [build(0xBB, 0xA5)]


def test_parse_garbage_returns_false():
    p = ABBAProtocol()
    for junk in (b"", H("abba11cc"), os.urandom(21), H("abba24ec") + bytes(36)):
        assert p.parse(junk) is False


def test_mode_codes_match_the_captured_packets():
    p = ABBAProtocol()
    p.parse(H("abba11cc01000405000c002400d20000000000004e"))      # captured: level mode, level 4
    assert p.cmd_mode("temperature") == [H("baab04bbad0000d1")]
    p.parse(H("abba11cc01010f05000c002500e20000000000006b"))      # captured: temperature mode, 15 degrees
    assert p.cmd_mode("level") == [H("baab04bbac0000d0")]


def test_fahrenheit_target_says_so():
    f = bytearray(S1)
    f[5], f[6], f[10] = 1, 68, 1
    p = ABBAProtocol()
    p.parse(bytes(f))
    frame = p.cmd_temp(22)[0]
    assert frame[:7] == H("baab04db480001") and frame[7] == sum(frame[:7]) & 0xFF


def test_clock_sync_matches_the_captured_packet():
    from datetime import datetime
    p = ABBAProtocol(clock=lambda: datetime(2026, 12, 27, 15, 42, 4))          # a Sunday
    assert p.cmd_setting("sync_clock", 0) == [bytes.fromhex("baab05ea0f2a040091")]
    assert "sync_clock" in {s.key for s in p.capabilities().settings}


def test_a_level_the_heater_refuses_becomes_the_highest():
    p = ABBAProtocol()
    f = bytearray.fromhex("abba11cc01000600010c002e02bc000104d2000000")
    p.parse(bytes(f))
    assert p.step_value("level") == 6
    p.note_step_limit("level", 6)
    assert p.capabilities().level_range == (1, 6)
    f[6] = 8                                                                   # it does go higher after all
    p.parse(bytes(f))
    assert p.capabilities().level_range == (1, 10)
    f[6] = 0                                                                   # switched off: no level
    p.parse(bytes(f))
    assert p.step_value("level") is None
