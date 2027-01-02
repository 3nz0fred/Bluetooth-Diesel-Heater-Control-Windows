import os
import struct

import pytest

from heater_app.protocols.neo import NeoProtocol, control, crc16_modbus

H = bytes.fromhex


def _framed(head: int, body: bytes) -> bytes:
    """head, len, body..., crc16 BE — len counts everything after the first two bytes."""
    frame = bytearray([head, 0]) + body + b"\x00\x00"
    frame[1] = len(frame) - 2
    crc = crc16_modbus(bytes(frame[:-2]))
    frame[-2:] = struct.pack(">H", crc)
    return bytes(frame)


def _status_5a25(state=5, volts=126, target=22, alt=1500, run_type=2, cabin=19) -> bytes:
    f = bytearray(39)
    f[0], f[1] = 0x5A, 0x25
    f[3], f[6], f[15] = state, volts, target
    f[32:34] = struct.pack(">H", alt)
    f[34], f[35] = run_type, cabin
    return bytes(f)


def test_crc16_modbus_known_value():
    assert crc16_modbus(b"123456789") == 0x4B37


def test_control_vectors():
    assert control(0x00, 1, 8, 1) == H("a50901000108000101fde2")
    assert control(0x51, 1, 30, 1) == H("a5090151011e00010134eb")
    assert control(0x5A, 2, 30, 1500) == H("a509015a021e05dc011ee7")
    assert control(0x5C, 2, 30, 1500) == H("a509015c021e05dc0178e7")


def test_startup_frame_layout():
    p = NeoProtocol(password=100000000, now=lambda: 0x01020304)
    frames = p.handshake()
    assert len(frames) == 3
    first = frames[0]
    assert first[:4] == H("290d5c00")
    assert first[4:8] == H("01020304")
    assert first[8:12] == H("05f5e100")
    assert first[12] == 0x01
    assert struct.unpack(">H", first[13:15])[0] == crc16_modbus(first[:13])
    assert frames[1][:4] == H("290dff00") and frames[1][8:12] == bytes(4)
    assert frames[2][:4] == H("290d5d00")


def test_parse_5a25():
    p = NeoProtocol()
    assert p.parse(_status_5a25()) is True
    s = p.state
    assert s.phase == "running"
    assert s.power_on is True
    assert s.voltage == pytest.approx(12.6)
    assert s.set_temp == 22
    assert s.altitude == 1500
    assert s.mode == "temperature"
    assert s.cabin_temp == 19


def test_commands_use_reported_values():
    p = NeoProtocol()
    p.parse(_status_5a25(run_type=2, target=22, alt=1500))
    assert p.cmd_power(False) == [control(0x5C, 2, 22, 1500)]
    assert p.cmd_temp(30) == [control(0x51, 2, 30, 1500)]
    assert p.cmd_level(4) == [control(0x51, 1, 17, 1500)]
    assert p.status_request() == control(0x00, 2, 22, 1500)


def test_target_range_from_5c16():
    body = bytearray(20)
    body[2], body[3] = 5, 35          # frame bytes 4 and 5
    p = NeoProtocol()
    p.parse(_framed(0x5C, bytes(body)))
    assert p.capabilities().temp_range == (5, 35)
    p.parse(_status_5a25(alt=900))
    assert p.cmd_temp(40) == [control(0x51, 2, 35, 900)]


def test_commands_refused_until_altitude_known():
    p = NeoProtocol()
    for build_cmd in (lambda: p.cmd_power(True), lambda: p.cmd_temp(20), lambda: p.cmd_level(3)):
        with pytest.raises(ValueError):
            build_cmd()


def test_stop_is_always_buildable():
    # an emergency stop must never be blocked by missing data; starting still is
    p = NeoProtocol()
    assert p.cmd_power(False) == [control(0x5C, 1, 8, 0)]
    with pytest.raises(ValueError):
        p.cmd_power(True)


def test_settings_reply_supplies_altitude():
    p = NeoProtocol()
    p.parse(_framed(0xA5, bytes([0x01, 0x00, 0x02, 0x16, 0x05, 0xDC])))   # run type 2, target 22, alt 1500
    assert p.state.altitude == 1500 and p.state.mode == "temperature"
    assert p.cmd_power(True) == [control(0x5A, 2, 22, 1500)]


@pytest.mark.parametrize("raw,code,air,other", [
    (0, 0, "", ""),
    (1, 1, "Supply voltage low", "Fault E01"),
    (2, 1, "Supply voltage low", "Fault E01"),
    (6, 5, "Overheating", "Fault E05"),
    (11, 10, "Ignition failure", "Fault E10"),
])
def test_fault_byte(raw, code, air, other):
    f = bytearray(_status_5a25())
    f[4] = raw
    p = NeoProtocol()
    p.parse(bytes(f))
    assert (p.state.error_code, p.state.error_text) == (code, other)       # controller type not reported
    body = bytearray(20)
    body[0], body[2], body[3] = 1, 8, 36                                   # frame byte 2: an air heater
    p.parse(_framed(0x5C, bytes(body)))
    p.parse(bytes(f))
    assert (p.state.error_code, p.state.error_text) == (code, air)


def test_levels_are_carried_as_temperatures():
    p = NeoProtocol()
    for level, target in enumerate((8, 11, 14, 17, 20, 23, 26, 29, 32, 35), 1):
        p.parse(_status_5a25(run_type=1, target=target))
        assert p.state.mode == "level" and p.state.set_level == level
        assert p.cmd_level(level) == [control(0x51, 1, target, 1500)]
    p.parse(_status_5a25(run_type=1, target=30))
    assert p.state.set_level == 8
    assert p.status_request() == control(0x00, 1, 30, 1500)                # echoed as reported
    p.parse(_status_5a25(run_type=1, target=3))
    assert p.state.set_level == 8                                          # below the ladder: no level


def test_level_target_stays_in_the_reported_range():
    body = bytearray(20)
    body[2], body[3] = 8, 30
    p = NeoProtocol()
    p.parse(_framed(0x5C, bytes(body)))
    p.parse(_status_5a25())
    assert p.cmd_level(10) == [control(0x51, 1, 30, 1500)]


@pytest.mark.parametrize("raw,phase,on", [(3, "ignition", True), (6, "cooldown", False)])
def test_the_remaining_run_states(raw, phase, on):
    p = NeoProtocol()
    p.parse(_status_5a25(state=raw))
    assert p.state.phase == phase and p.state.power_on is on


def test_tank_and_pump_are_choices_from_a_list():
    body = bytearray(20)
    body[2], body[3] = 8, 36
    body[11:15] = bytes((1, 0, 4, 1))                                      # frame bytes 13-16
    p = NeoProtocol()
    p.parse(_framed(0x5C, bytes(body)))
    assert p.state.info["Tank"] == "15 L" and p.state.info["Pump flow"] == "22 ml"


def test_shutdown_states():
    p = NeoProtocol()
    p.parse(_status_5a25(state=7))
    assert p.state.phase == "cooldown" and p.state.power_on is False
    p.parse(_status_5a25(state=0))
    assert p.state.phase == "off"


def test_parse_garbage_returns_false():
    p = NeoProtocol()
    for junk in (b"", b"\x5a", os.urandom(39)[:5], H("5a25") + bytes(10)):
        assert p.parse(junk) is False


def test_voltage_of_a_24_volt_system():
    f = bytearray(39)
    f[0], f[1], f[5], f[6], f[34] = 0x5A, 37, 1, 0x18, 1           # 0x0118 = 28.0 V
    p = NeoProtocol()
    p.parse(bytes(f))
    assert p.state.voltage == 28.0
    f[6] = 126                                                      # byte 5 isn't part of the voltage here
    p.parse(bytes(f))
    assert p.state.voltage == 12.6


def _pump(p, state, tenths):
    f = bytearray(_status_5a25(state=state))
    f[16] = tenths
    assert p.parse(bytes(f))
    return p.state.info["Fuel pump"], p.state.pump_on


def test_a_board_that_never_reports_its_pump_is_not_called_off():
    p = NeoProtocol()
    assert _pump(p, 0, 0) == ("0.0 Hz", False)
    assert _pump(p, 3, 0) == ("0.0 Hz", False)           # ignition: the glow plug goes first
    assert _pump(p, 5, 0) == ("Not reported", None)      # a Sunster HTB1 sends 0 for the whole burn
    assert _pump(p, 6, 0) == ("0.0 Hz", False)


def test_a_board_that_reports_its_pump_is_believed_at_zero_too():
    p = NeoProtocol()
    assert _pump(p, 5, 23) == ("2.3 Hz", True)
    assert _pump(p, 5, 0) == ("0.0 Hz", False)
